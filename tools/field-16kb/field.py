#!/usr/bin/env python3
"""Field test: does the published "move to Sceneform 1.24.0" advice hold on an app we did not write?

Each CI job takes one app (the list arrives as an opaque workflow input, it is never printed),
builds it untouched, then applies the advice in cumulative stages and records what happens:

  S0  the app as its authors left it
  S1  the dependency line only
  S2  S1 + the README list (compileSdk 34, Java/Kotlin 17, Kotlin 1.9+), JDK 17
  S3  S2 + what 16 KB packaging needs when AGP is older than 8.5.1

Nothing identifying goes to the log. Everything else is encrypted by the workflow.
"""
import base64, json, os, re, shutil, struct, subprocess, sys, time, zipfile

OUT = os.environ.get("FIELD_OUT", "/tmp/field-out")
WORK = os.environ.get("FIELD_WORK", "/tmp/field-work")
VERSION = os.environ.get("FIELD_VERSION", "1.24.0")
REPO_DIR = os.environ.get("FIELD_MAVEN", "")          # optional local Maven repo holding VERSION
SDK = os.environ.get("ANDROID_HOME", "/usr/local/lib/android/sdk")
SKIP = {".git", "build", ".gradle", "node_modules", ".idea"}


def say(msg):
    print(msg, flush=True)


def run(cmd, cwd, log, env=None, timeout=1500):
    with open(log, "ab") as f:
        f.write(("\n$ " + " ".join(cmd) + "\n").encode())
        f.flush()
        try:
            return subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, env=env, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            f.write(b"\nTIMEOUT\n")
            return 124


def files(root, names=None, exts=None):
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in SKIP]
        for f in fs:
            if (names and f in names) or (exts and f.endswith(exts)):
                yield os.path.join(d, f)


def read(p):
    with open(p, encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write(p, s):
    with open(p, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(s)


def gradle_files(root):
    return sorted(files(root, names={"gradle.properties", "libs.versions.toml"}, exts=(".gradle", ".gradle.kts", ".versions.toml")))


def ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or "")[:3]) or (0,)


def first(pats, texts):
    for p in pats:
        for t in texts:
            m = re.search(p, t)
            if m:
                return m.group(1)
    return None


def detect(root):
    texts = [read(p) for p in gradle_files(root)]
    wrap = os.path.join(root, "gradle/wrapper/gradle-wrapper.properties")
    g = re.search(r"gradle-([\d.]+\d)", read(wrap)) if os.path.exists(wrap) else None
    return {
        "gradle": g.group(1) if g else None,
        "agp": first([r"com\.android\.tools\.build:gradle:([\d][\w.\-]+)",
                      r"com\.android\.(?:application|library)['\"]\)?\s*version\s*\(?['\"]([\d][\w.\-]+)",
                      r"(?m)^\s*(?:agp|android-?[gG]radle-?[pP]lugin|android_gradle\w*|androidGradle\w*|gradle_version|android)\s*=\s*['\"]([\d][\w.\-]+)"], texts),
        "kotlin": first([r"kotlin-gradle-plugin:([\d][\w.\-]+)", r"ext\.kotlin_version\s*=\s*['\"]([\d.]+)",
                         r"kotlin_version\s*=\s*['\"]([\d.]+)",
                         r"org\.jetbrains\.kotlin\.android['\"]\)?\s*version\s*\(?['\"]([\d.]+)",
                         r"kotlin\(['\"]android['\"]\)\s*version\s*['\"]([\d.]+)",
                         r"(?m)^\s*kotlin\w*\s*=\s*['\"]([\d][\w.\-]+)"], texts),
        "compileSdk": first([r"compileSdk(?:Version)?\s*[=(]?\s*\(?(\d+)"], texts),
        "targetSdk": first([r"targetSdk(?:Version)?\s*[=(]?\s*\(?(\d+)"], texts),
        "minSdk": first([r"minSdk(?:Version)?\s*[=(]?\s*\(?(\d+)"], texts),
        "sceneform": first([r"com\.gorisse\.thomas\.sceneform:[\w\-]+:([\w.\-]+)", r"com\.google\.ar\.sceneform[\w.]*:[\w\-]+:([\w.\-]+)",
                            r"sceneform\w*\s*=\s*['\"]([\d.]+)"], texts),
    }


def jdk_for(info, want17):
    g, a = ver(info["gradle"]), ver(info["agp"])
    if a >= (8,):
        j = "17"
    elif want17 and g >= (7, 3):
        j = "17"
    elif g >= (5,) and a >= (4,):
        j = "11"
    else:
        j = "8"
    return j, os.environ.get(f"JAVA_HOME_{j}_X64", "")


# ---------------------------------------------------------------- edits

GROUPS = r"com\.gorisse\.thomas\.sceneform"


def subst(root, fn):
    changed = []
    for p in gradle_files(root):
        s = read(p)
        n = fn(p, s)
        if n != s:
            write(p, n)
            changed.append(os.path.relpath(p, root))
    return changed


def fix_toml_ref(s, key_pat, new):
    """Pins `version.ref = "x"` of the matching library lines to a literal version."""
    out = []
    for line in s.splitlines(keepends=True):
        if re.search(key_pat, line):
            line = re.sub(r"version\.ref\s*=\s*\"[^\"]+\"", f'version = "{new}"', line)
            line = re.sub(r"version\s*=\s*\"[^\"]+\"", f'version = "{new}"', line)
            line = re.sub(rf"({GROUPS}:[\w\-]+):[\w.\-]+", rf"\1:{new}", line)
        out.append(line)
    return "".join(out)


def edit_fork_dep(p, s):
    if p.endswith(".toml"):
        return fix_toml_ref(s, GROUPS, VERSION)
    s = re.sub(rf"({GROUPS}:[\w\-]+):[^'\"@\s)]+", rf"\1:{VERSION}", s)
    return re.sub(rf"(group\s*[:=]\s*['\"]{GROUPS}['\"]\s*,\s*name\s*[:=]\s*['\"][\w\-]+['\"]\s*,\s*version\s*[:=]\s*)['\"][^'\"]+['\"]", rf"\1'{VERSION}'", s)


def drop_calls(s, name):
    """Removes every `name(...)` statement, parentheses balanced."""
    while True:
        m = re.search(rf"(?m)^[ \t]*{re.escape(name)}\s*\(", s)
        if not m:
            return s
        i, depth = m.end(), 1
        while i < len(s) and depth:
            depth += {"(": 1, ")": -1}.get(s[i], 0)
            i += 1
        s = s[:m.start()] + s[i:]


def edit_google_dep(p, s):
    if p.endswith(".properties"):
        return s
    if p.endswith(".toml"):
        seen = []
        out = []
        for line in s.splitlines(keepends=True):
            if re.search(r"com\.google\.ar\.sceneform", line):
                if seen or "plugin" in line:
                    key = line.split("=")[0].strip()
                    line = f'{key} = {{ module = "com.gorisse.thomas.sceneform:sceneform", version = "{VERSION}" }}\n' if "plugin" not in line else ""
                else:
                    seen.append(1)
                    key = line.split("=")[0].strip()
                    line = f'{key} = {{ module = "com.gorisse.thomas.sceneform:sceneform", version = "{VERSION}" }}\n'
            out.append(line)
        return "".join(out)
    s = drop_calls(s, "sceneform.asset")
    done, out, comment, depth = False, [], False, 0
    for line in s.splitlines(keepends=True):
        if depth:                       # inside the closure of a dependency that was just removed
            depth += line.count("{") - line.count("}")
            continue
        code = re.split(r"(?<!:)//", line)[0]
        bare = re.sub(r"\"[^\"\n]*\"|'[^'\n]*'", "", line)  # "META-INF/*" does not open a comment
        bare = bare.split("//")[0]
        was = comment
        if "/*" in bare and "*/" not in bare.split("/*", 1)[1]:
            comment = True
        elif "*/" in bare:
            comment = False
        if not was and "/*" not in bare and re.search(r"com\.google\.ar\.sceneform", code):
            if re.search(r"plugin", code):
                continue
            if re.search(r"(implementation|api|compile)\b", code):
                if not done:
                    ind = re.match(r"\s*", line).group(0)
                    out.append(f'{ind}implementation("com.gorisse.thomas.sceneform:sceneform:{VERSION}")\n')
                    done = True
                depth = max(0, line.count("{") - line.count("}"))
                continue
        out.append(line)
    return "".join(out)


def add_maven_central(p, s):
    if p.endswith((".toml", ".properties")):
        return s
    extra = f'\n        maven {{ url = uri("{REPO_DIR}") }}' if REPO_DIR else ""

    def rep(m):
        body = m.group(0)
        add = extra + ("" if "mavenCentral" in s[m.start():m.start() + 600] else "\n        mavenCentral()")
        return body + add
    return re.sub(r"repositories\s*\{", rep, s)


def bump_sdk(level):
    def f(p, s):
        if p.endswith(".properties"):
            return s

        def rep(m):
            return m.group(1) + (str(level) if int(m.group(2)) < level else m.group(2))
        s = re.sub(r"(compileSdk(?:Version)?\s*[=(]?\s*\(?\"?)(\d+)", rep, s)
        return re.sub(r"(?m)^(\s*(?:android-?)?compile-?[sS]dk(?:-?[vV]ersion)?\s*=\s*\"?)(\d+)", rep, s)
    return f


def java17(p, s):
    if p.endswith((".toml", ".properties")):
        return re.sub(r"(?m)^(\s*(?:jvmTarget|java|jdk|javaVersion)\s*=\s*\")(?:1\.8|8|11)(\")", r"\g<1>17\2", s) if p.endswith(".toml") else s
    s = re.sub(r"VERSION_(?:1_8|1_9|9|10|11)\b", "VERSION_17", s)
    s = re.sub(r"(jvmTarget\s*=\s*)['\"](?:1\.8|8|11)['\"]", r'\1"17"', s)
    s = re.sub(r"JVM_(?:1_8|11)\b", "JVM_17", s)
    s = re.sub(r"((?:source|target)Compatibility\s*=?\s*)['\"]?1\.8['\"]?", r"\1JavaVersion.VERSION_17", s)
    s = re.sub(r"(JavaLanguageVersion\.of\()\s*(?:8|11)\s*\)", r"\g<1>17)", s)
    s = re.sub(r"(jvmToolchain\()\s*(?:8|11)\s*\)", r"\g<1>17)", s)
    if "com.android." in s and "sourceCompatibility" not in s and re.search(r"(?m)^android\s*\{", s):
        s = re.sub(r"(?m)^android\s*\{", "android {\n    compileOptions {\n        sourceCompatibility = JavaVersion.VERSION_17\n        targetCompatibility = JavaVersion.VERSION_17\n    }", s, count=1)
    return s


def kotlin19(p, s):
    K, COMPOSE, KSP = "1.9.24", "1.5.14", "1.9.24-1.0.20"

    def rep(m):
        return m.group(1) + (K if ver(m.group(2)) < (1, 9) else m.group(2))
    if not p.endswith(".properties"):
        old = [m.group(2) for m in re.finditer(r"(kotlin-gradle-plugin:|kotlin_version\s*=\s*['\"]|org\.jetbrains\.kotlin[\w.]*['\"]\)?\s*version\s*\(?['\"]|kotlin\(['\"][\w.]+['\"]\)\s*version\s*['\"])(\d[\w.\-]+)", s)]
        s = re.sub(r"(kotlin-gradle-plugin:|kotlin_version\s*=\s*['\"]|org\.jetbrains\.kotlin[\w.\-]*['\"]\)?\s*version\s*\(?['\"]|kotlin\(['\"][\w.]+['\"]\)\s*version\s*['\"])(\d[\w.\-]+)", rep, s)
        if p.endswith(".toml"):
            s = re.sub(r"(?m)^(\s*kotlin\w*\s*=\s*\")(1\.[0-8][\w.\-]*)", lambda m: m.group(1) + K, s)
            s = re.sub(r"(?m)^(\s*ksp\w*\s*=\s*\")(1\.[0-8][\w.\-]*)", lambda m: m.group(1) + KSP, s)
        s = re.sub(r"(com\.google\.devtools\.ksp['\"]\)?\s*version\s*\(?['\"])(1\.[0-8][\w.\-]*)", lambda m: m.group(1) + KSP, s)
    return s


def compose_compiler(p, s):
    return re.sub(r"(kotlinCompilerExtensionVersion\s*=?\s*)(['\"][\d.]+['\"]|\w[\w.]*)", lambda m: m.group(1) + '"1.5.14"', s)


def agp87(root):
    def f(p, s):
        def rep(m):
            return m.group(1) + ("8.7.3" if (8,) <= ver(m.group(2)) < (8, 5, 1) else m.group(2))
        s = re.sub(r"(com\.android\.tools\.build:gradle:)(\d[\w.\-]+)", rep, s)
        s = re.sub(r"(com\.android\.(?:application|library|test|dynamic-feature)['\"]\)?\s*version\s*\(?['\"])(\d[\w.\-]+)", rep, s)
        if p.endswith(".toml"):
            s = re.sub(r"(?m)^(\s*(?:agp|android-?[gG]radle-?[pP]lugin|androidGradle\w*|android)\s*=\s*\")(8[\w.\-]+)", rep, s)
        return s
    ch = subst(root, f)
    w = os.path.join(root, "gradle/wrapper/gradle-wrapper.properties")
    if ch and os.path.exists(w):
        s = read(w)
        g = ver(detect(root)["gradle"])
        if g < (8, 9):
            write(w, re.sub(r"gradle-[\d.]+\d-(all|bin)\.zip", r"gradle-8.9-\1.zip", s))
            ch.append("gradle-wrapper.properties")
    return ch


def legacy_packaging(p, s):
    if not p.endswith((".gradle", ".gradle.kts")) or not ("com.android.application" in s or "applicationId" in s) or not re.search(r"(?m)^android\s*\{", s):
        return s
    eq = "useLegacyPackaging = true"
    return re.sub(r"(?m)^android\s*\{", "android {\n    packagingOptions {\n        jniLibs {\n            " + eq + "\n        }\n    }", s, count=1)


# ---------------------------------------------------------------- checks

def elf_align(b):
    if b[:4] != b"\x7fELF":
        return None
    is64 = b[4] == 2
    if is64:
        off, size, n = struct.unpack_from("<Q", b, 32)[0], *struct.unpack_from("<HH", b, 54)
        return min((struct.unpack_from("<Q", b, off + i * size + 48)[0] for i in range(n) if struct.unpack_from("<I", b, off + i * size)[0] == 1), default=0)
    off, size, n = struct.unpack_from("<I", b, 28)[0], *struct.unpack_from("<HH", b, 42)
    return min((struct.unpack_from("<I", b, off + i * size + 28)[0] for i in range(n) if struct.unpack_from("<I", b, off + i * size)[0] == 1), default=0)


def check_archive(path):
    """Per native library: LOAD alignment, and zip alignment when it is stored uncompressed."""
    rows = []
    with zipfile.ZipFile(path) as z, open(path, "rb") as raw:
        for i in z.infolist():
            m = re.search(r"(?:^|/)lib/([\w\-]+)/([^/]+\.so)$", i.filename)
            if not m:
                continue
            raw.seek(i.header_offset)
            h = raw.read(30)
            nl, el = struct.unpack_from("<HH", h, 26)
            data = i.header_offset + 30 + nl + el
            rows.append({"abi": m.group(1), "so": m.group(2), "elf": elf_align(z.read(i)), "stored": i.compress_type == 0, "zip16k": data % 16384 == 0, "zip4k": data % 4096 == 0})
        cfg = z.read("BundleConfig.pb") if "BundleConfig.pb" in z.namelist() else None
    res = {"file": os.path.basename(path), "libs": rows}
    b64 = [r for r in rows if r["abi"] in ("arm64-v8a", "x86_64")]
    res["n64"] = len(b64)
    res["elf_bad"] = sorted({r["so"] for r in b64 if (r["elf"] or 0) < 16384})
    if cfg is None:
        res["zip_bad"] = sorted({r["so"] for r in b64 if r["stored"] and not r["zip16k"]})
    else:
        res["bundle_page_alignment"] = bundle_alignment(cfg)
        res["zip_bad"] = [] if res["bundle_page_alignment"] in ("16K", "64K", "compressed") else ["bundle config: " + res["bundle_page_alignment"]]
    res["ok"] = not res["elf_bad"] and not res["zip_bad"]
    return res


def fields(b):
    i, out = 0, []

    def varint(i):
        v = s = 0
        while True:
            c = b[i]
            v |= (c & 127) << s
            i += 1
            s += 7
            if c < 128:
                return v, i
    while i < len(b):
        k, i = varint(i)
        if k & 7 == 0:
            v, i = varint(i)
        elif k & 7 == 2:
            n, i = varint(i)
            v, i = b[i:i + n], i + n
        elif k & 7 == 5:
            v, i = b[i:i + 4], i + 4
        else:
            v, i = b[i:i + 8], i + 8
        out.append((k >> 3, v))
    return out


def bundle_alignment(cfg):
    # BundleConfig.optimizations(2).uncompress_native_libraries(2){enabled=1, alignment=2}
    for k, v in fields(cfg):
        if k == 2:
            for k2, v2 in fields(v):
                if k2 == 2:
                    d = dict(fields(v2))
                    if not d.get(1):
                        return "compressed"
                    return {0: "unspecified", 1: "4K", 2: "16K", 3: "64K"}.get(d.get(2, 0), "?")
    return "unspecified"


# ---------------------------------------------------------------- build

def prepare(root):
    """Environment the app expects from its authors' machine, not a change to the app."""
    write(os.path.join(root, "local.properties"), f"sdk.dir={SDK}\n")
    notes = []
    gw = os.path.join(root, "gradlew")
    if os.path.exists(gw):
        s = read(gw)
        if "\r\n" in s:
            write(gw, s.replace("\r\n", "\n"))
        os.chmod(gw, 0o755)
    for p in gradle_files(root):
        s = read(p)
        if p.endswith("gradle.properties") and "org.gradle.java.home" in s:
            write(p, re.sub(r"(?m)^\s*org\.gradle\.java\.home.*$", "", s))
            notes.append("removed the authors' own org.gradle.java.home")
        d = os.path.dirname(p)
        if re.search(r"com\.google\.gms\.google-services|google-services['\"]?\)|libs\.plugins\.[\w.]*(?:google|gms)[\w.]*services", s) and "com.android.application" + "" in s or \
           (re.search(r"google[.\-]?(?:gms[.\-]?)?(?:google[.\-]?)?services", s) and re.search(r"applicationId", s)):
            if not any(files(d, names={"google-services.json"})):
                ids = {re.sub(r"['\"]", "", x) for x in re.findall(r"applicationId\s*=?\s*(['\"][\w.]+['\"])", s)}
                sfx = re.findall(r"applicationIdSuffix\s*=?\s*['\"]([\w.]+)['\"]", s)
                ids |= {i + x for i in list(ids) for x in sfx}
                cl = [{"client_info": {"mobilesdk_app_id": "1:1:android:1", "android_client_info": {"package_name": i}}, "oauth_client": [], "api_key": [{"current_key": "x"}], "services": {"appinvite_service": {"other_platform_oauth_client": []}}} for i in sorted(ids)]
                write(os.path.join(d, "google-services.json"), json.dumps({"project_info": {"project_number": "1", "project_id": "x", "storage_bucket": "x"}, "client": cl, "configuration_version": "1"}))
                notes.append("dummy google-services.json")
    return notes


def app_modules(root):
    """The application modules that (transitively) ship Sceneform; all application modules if unsure."""
    mods = []
    for p in gradle_files(root):
        if not p.endswith((".gradle", ".gradle.kts")) or os.path.dirname(p) == root:
            continue
        s = read(p)
        if "applicationId" in s or "com.android.application" in s or re.search(r"alias\(libs\.plugins\.[\w.]*application", s):
            rel = os.path.relpath(os.path.dirname(p), root)
            mods.append((("sceneform" in s.lower()), ":" + rel.replace("/", ":")))
    best = [m for hit, m in mods if hit] or [m for _, m in mods]
    return sorted(set(best))[:2]


ERR = [
    ("class file has wrong version|class file major version|bad class file|Unsupported class file", "java-bytecode-version"),
    (r"compiled with an incompatible version of Kotlin|binary version of its metadata is", "kotlin-metadata"),
    (r"requires libraries and applications that\s+depend on it to compile against version", "compileSdk-too-low"),
    (r"requires Android Gradle plugin|minAndroidGradlePluginVersion", "agp-too-old-for-dependency"),
    (r"uses-sdk:minSdkVersion \d+ cannot be smaller", "minSdk"),
    (r"Inconsistent JVM-target|jvm target compatibility should be set", "jvm-target-mismatch"),
    (r"Duplicate class", "duplicate-class"),
    (r"Could not (?:find|resolve|download)", "dependency-unresolved"),
    (r"Manifest merger failed", "manifest-merger"),
    (r"failed to load include path|Failed to transform|RES_TABLE_TYPE", "aapt-or-transform"),
    (r"Namespace not specified|Incorrect package=", "namespace"),
    (r"SDK location not found|failed to find target|Failed to install", "sdk"),
    (r"Unsupported class file major version", "gradle-too-old-for-jdk"),
    (r"OutOfMemoryError|GC overhead", "oom"),
    (r"com\.google\.ar\.sceneform\.plugin.*not found|Plugin with id 'com\.google\.ar\.sceneform", "sceneform-plugin"),
    (r"Invoke-customs|D8:|R8:|Error while dexing", "dexing"),
]


def classify(log):
    s = read(log)
    r = {k: len(re.findall(p, s)) for p, k in ERR}
    r = {k: v for k, v in r.items() if v}
    r["javac-errors"] = len(re.findall(r"(?m)^\S+\.java:\d+: error:", s))
    r["kotlin-errors"] = len(re.findall(r"(?m)^e: ", s))
    r["sceneform-source-errors"] = len(re.findall(r"(?mi)^(?:e: |\S+\.java:\d+: error:).*", s)) and len(
        re.findall(r"(?mi)(?:cannot find symbol|unresolved reference|does not override|overrides nothing|is never thrown|incompatible types|type mismatch|no value passed|cannot be applied|already defines|unreported exception)", s))
    return {k: v for k, v in r.items() if v}


def build(root, stage, mods, want17, bundle=False):
    info = detect(root)
    j, home = jdk_for(info, want17)
    env = dict(os.environ, JAVA_HOME=home, GRADLE_OPTS="-Dorg.gradle.daemon=true")
    for k in ("GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN"):
        env.pop(k, None)
    log = f"{OUT}/{stage}.log"
    t = time.time()
    tasks = [f"{m}:assembleDebug" for m in mods]
    rc = run(["./gradlew", *tasks, "--console=plain", "--stacktrace", "--continue", "-Dorg.gradle.jvmargs=-Xmx5g -XX:MaxMetaspaceSize=1g"], root, log, env)
    if rc and re.search(r"Connection reset|Read timed out|502 Bad Gateway|503 Service|handshake", read(log)):
        rc = run(["./gradlew", *tasks, "--console=plain", "--stacktrace", "--continue", "-Dorg.gradle.jvmargs=-Xmx5g -XX:MaxMetaspaceSize=1g"], root, log, env)
    res = {"stage": stage, "jdk": j, "info": info, "rc": rc, "seconds": round(time.time() - t)}
    if rc:
        res["errors"] = classify(log)
        return res
    apks = [p for p in files_all(root) if p.endswith(".apk") and "/outputs/" in p and "androidTest" not in p]
    keep = []
    for n, p in enumerate(apks[:2]):
        dst = f"{WORK}/{stage}-{n}.apk"
        shutil.copy(p, dst)
        keep.append(dst)
    res["apk"] = [check_archive(p) for p in keep]
    za = sorted([d for d in os.listdir(f"{SDK}/build-tools")], key=ver)[-1]
    for n, p in enumerate(keep):
        res["apk"][n]["zipalign"] = run([f"{SDK}/build-tools/{za}/zipalign", "-c", "-P", "16", "-v", "4", p], root, f"{OUT}/{stage}.zipalign.txt")
    res["kept"] = keep
    if bundle and keep:
        rc2 = run(["./gradlew", f"{mods[0]}:bundleDebug", "--console=plain", "-Dorg.gradle.jvmargs=-Xmx5g -XX:MaxMetaspaceSize=1g"], root, f"{OUT}/{stage}.bundle.log", env)
        aabs = [p for p in files_all(root) if p.endswith(".aab") and "/outputs/" in p]
        if rc2 == 0 and aabs:
            res["aab"] = check_archive(aabs[0])
    return res


def files_all(root):
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in {".git", "node_modules", ".gradle", "intermediates"}]
        for f in fs:
            yield os.path.join(d, f)


def candidate(branch):
    """Builds the proposed library version from its branch into ~/.m2, in this job."""
    d, log = f"{WORK}/lib", f"{OUT}/library.log"
    rc = run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", "-b", branch, "https://github.com/sceneview/sceneform-android.git", d], "/", log)
    rc = rc or run(["git", "sparse-checkout", "set", "--no-cone", "/*", "!/docs/", "!/samples/*/src/main/assets/", "!/samples/*/assets-sources/"], d, log)
    if rc:
        return None
    env = dict(os.environ, JAVA_HOME=os.environ.get("JAVA_HOME_17_X64", ""))
    rc = run(["./gradlew", ":core:publishToMavenLocal", ":ux:publishToMavenLocal", ":sceneform:publishToMavenLocal", "--console=plain"], d, log, env)
    v = re.search(r"VERSION_NAME=(\S+)", read(f"{d}/gradle.properties"))
    return v.group(1) if rc == 0 and v else None


def use_candidate(new):
    def f(p, s):
        s = re.sub(rf"({GROUPS}:[\w\-]+:){re.escape(VERSION)}", rf"\g<1>{new}", s)
        s = re.sub(rf"(({GROUPS})[^\n]*version\s*=\s*\"){re.escape(VERSION)}\"", rf'\g<1>{new}"', s)
        if p.endswith((".gradle", ".gradle.kts")):
            s = re.sub(r"repositories\s*\{", lambda m: m.group(0) + "\n        mavenLocal()", s)
        return s
    return f


def ok16(r):
    return r["rc"] == 0 and r.get("apk") and all(a["ok"] and a["n64"] for a in r["apk"]) and (not r.get("aab") or r["aab"]["ok"])


def line(r):
    if r["rc"]:
        return f"{r['stage']}: BUILD FAILED jdk{r['jdk']} {r['seconds']}s {json.dumps(r['errors'])}"
    a = r["apk"][0] if r.get("apk") else {}
    b = r.get("aab", {})
    return (f"{r['stage']}: built jdk{r['jdk']} {r['seconds']}s agp={r['info']['agp']} compileSdk={r['info']['compileSdk']} libs64={a.get('n64')} "
            f"elf_bad={a.get('elf_bad')} zip_bad={a.get('zip_bad')} bundle={b.get('bundle_page_alignment')} zipalign={a.get('zipalign')}")


def main():
    idx = int(sys.argv[1])
    ev = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
    app = json.loads(base64.b64decode(ev["inputs"]["payload"]))[idx]
    owner, name = app["repo"].split("/")
    for s in {app["repo"], owner, name, app.get("dir", "")} - {""}:
        print(f"::add-mask::{s}")
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(WORK, exist_ok=True)
    src = f"{WORK}/src"
    os.makedirs(src, exist_ok=True)
    glog = f"{OUT}/git.log"
    run(["git", "init", "-q"], src, glog)
    rc = run(["git", "fetch", "-q", "--depth", "1", f"https://github.com/{app['repo']}.git", app["sha"]], src, glog)
    rc = rc or run(["git", "checkout", "-q", "FETCH_HEAD"], src, glog)
    if rc:
        say(f"app {app['k']}: clone failed")
        sys.exit(1)
    root = os.path.join(src, app.get("dir", "")) if app.get("dir") else src
    if not os.path.exists(os.path.join(root, "gradle/wrapper/gradle-wrapper.jar")):
        g = detect(root)["gradle"] or "8.9"
        tmp = f"{WORK}/wrap"
        os.makedirs(tmp, exist_ok=True)
        write(f"{tmp}/settings.gradle", "")
        run(["gradle", "wrapper", "--gradle-version", g], tmp, glog)
        os.makedirs(os.path.join(root, "gradle/wrapper"), exist_ok=True)
        for f in ("gradle/wrapper/gradle-wrapper.jar", "gradlew"):
            shutil.copy(os.path.join(tmp, f), os.path.join(root, f))
        if not os.path.exists(os.path.join(root, "gradle/wrapper/gradle-wrapper.properties")):
            shutil.copy(os.path.join(tmp, "gradle/wrapper/gradle-wrapper.properties"), os.path.join(root, "gradle/wrapper/gradle-wrapper.properties"))
    rep = {"k": app["k"], "kind": app["kind"], "notes": prepare(root), "stages": [], "edits": {}}
    run(["git", "add", "-Af", "."], src, glog)
    run(["git", "-c", "user.name=ci", "-c", "user.email=ci@example.invalid", "commit", "-qm", "base"], src, glog)
    mods = app.get("mods") or app_modules(root)
    rep["mods"] = mods
    rep["info"] = detect(root)
    say(f"app {app['k']} kind={app['kind']} modules={len(mods)} " + json.dumps(rep["info"]))

    def stage(r):
        rep["stages"].append(r)
        say(line(r))
        json.dump(rep, open(f"{OUT}/report.json", "w"), indent=1)
        return r

    s0 = stage(build(root, "S0", mods, False))
    if s0["rc"] and not app.get("force"):
        s0b = stage(build(root, "S0-jdk17", mods, True)) if s0["jdk"] != "17" and ver(rep["info"]["gradle"]) >= (7, 3) else None
    dep = edit_fork_dep if app["kind"] == "fork" else edit_google_dep
    rep["edits"]["S1"] = subst(root, dep) + subst(root, add_maven_central)
    cur = stage(build(root, "S1", mods, True, bundle=True))
    toolchain = set(cur.get("errors", {})) - {"javac-errors", "kotlin-errors", "sceneform-source-errors"}
    if cur["rc"] and (toolchain or not cur.get("errors")):
        e = subst(root, bump_sdk(34)) + subst(root, java17)
        k = detect(root)["kotlin"]
        ek = subst(root, kotlin19)
        if ek:
            e += ek + subst(root, compose_compiler)
        rep["edits"]["S2"] = e
        rep["kotlin_before"] = k
        cur = stage(build(root, "S2", mods, True, bundle=True))
    if cur["rc"] == 0 and not ok16(cur):
        rep["edits"]["S3"] = agp87(root) or subst(root, legacy_packaging)
        cur = stage(build(root, "S3", mods, True, bundle=True))
    released = cur
    branch = ev["inputs"].get("candidate") or ""
    if branch:
        v = candidate(branch)
        say(f"candidate library: {v or 'did not build'}")
        if v:
            rep["edits"]["S4"] = subst(root, use_candidate(v))
            cand = stage(build(root, "S4", mods, True, bundle=True))
            if cand["rc"] and "S2" not in rep["edits"] and set(cand["errors"]) - {"javac-errors", "kotlin-errors", "sceneform-source-errors"}:
                rep["edits"]["S2"] = subst(root, bump_sdk(34)) + subst(root, java17) + subst(root, kotlin19)
                cand = stage(build(root, "S5", mods, True, bundle=True))
            if cand["rc"] == 0 and not ok16(cand) and "S3" not in rep["edits"]:
                # The other way that the guide gives: keep the plugin, compress the libraries.
                kept = {p: read(p) for p in gradle_files(root)}
                rep["edits"]["S6L"] = subst(root, legacy_packaging)
                leg = stage(build(root, "S6L", mods, True, bundle=True))
                rep["legacy_ok"], rep["apk_legacy"] = ok16(leg), leg["kept"][0] if leg.get("kept") else None
                for p, text in kept.items():
                    write(p, text)
                rep["edits"]["S3"] = agp87(root) or subst(root, legacy_packaging)
                cand = stage(build(root, "S6", mods, True, bundle=True))
            rep["candidate_ok"] = ok16(cand)
            rep["apk_candidate"] = cand["kept"][0] if cand.get("kept") else None
    run(["git", "diff", "HEAD", "--", "*.gradle", "*.kts", "*.toml", "*.properties", "*.xml", "*.java", "*.kt"], src, f"{OUT}/advice.diff")
    run(["bash", "-c", "grep -rhoE 'import com\\.google\\.ar\\.sceneform[A-Za-z0-9_.*]*' --include=*.java --include=*.kt . | sort | uniq -c | sort -rn"], root, f"{OUT}/imports.txt")
    rep["final_ok"] = ok16(cur)
    rep["apk_before"] = next((s["kept"][0] for s in rep["stages"] if s["stage"].startswith("S0") and s.get("kept")), None)
    rep["apk_after"] = cur["kept"][0] if cur.get("kept") else None
    json.dump(rep, open(f"{OUT}/report.json", "w"), indent=1)
    say(f"RESULT app {app['k']}: baseline={'ok' if rep['apk_before'] else 'broken'} advice={'16KB OK at ' + cur['stage'] if rep['final_ok'] else 'NOT OK'} candidate={rep.get('candidate_ok')}")


if __name__ == "__main__":
    main()
