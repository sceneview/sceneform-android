#!/usr/bin/env python3
"""Converts Sceneform binary models (.sfb) to glTF (.glb), for apps that lost the original model.

Usage:  python3 sfb2glb.py model.sfb [other.sfb ...]

Writes model.glb next to model.sfb. No dependency, Python 3.8 or newer.

Converted: geometry, normals, texture coordinates, the model scale and offset, and the materials
(colors, metallic, roughness, opacity, unlit, and the textures stored as PNG or JPEG).
Not converted, with a warning: animations, skeletons, and what a custom material computes itself.
When you still have the original .obj, .fbx or .gltf file, convert that file instead.
"""
import json
import os
import struct
import sys

FORMATS = {1: "f", 2: "ff", 3: "fff", 4: "ffff", 5: "HH", 6: "HHHH", 7: "BBBB"}  # vertex types
POSITION, COLOR, TEXCOORD, ORIENTATION = 1, 2, 3, 6  # vertex usages
VALUES = {2: "f", 3: "fff", 4: "ffff", 6: "ff", 7: "B", 11: "i"}  # material parameter types
SAMPLER = 5
# The materials that Sceneform gives to a model. Any other name is a material written by the app's authors.
STOCK = {"OBJ Material", "FBX Material", "Gltf 2 Metallic-Roughness Material"}
UNLIT, TRANSPARENT, MASKED, FADE = 0, 1, 3, 4  # Filament enums: one shading model, three blending modes


class Table:
    """The part of the FlatBuffers format that .sfb files use. A field is named by its offset."""

    def __init__(self, data, pos):
        self.data, self.pos = data, pos
        self.vtable = pos - struct.unpack_from("<i", data, pos)[0]
        self.size = struct.unpack_from("<H", data, self.vtable)[0]

    def offset(self, field):
        return struct.unpack_from("<H", self.data, self.vtable + field)[0] if field < self.size else 0

    def value(self, field, fmt, default=0):
        o = self.offset(field)
        return struct.unpack_from("<" + fmt, self.data, self.pos + o)[0] if o else default

    def target(self, field):
        o = self.offset(field)
        return self.pos + o + struct.unpack_from("<I", self.data, self.pos + o)[0] if o else 0

    def table(self, field):
        t = self.target(field)
        return Table(self.data, t) if t else None

    def vector(self, field):
        t = self.target(field)
        return (t + 4, struct.unpack_from("<I", self.data, t)[0]) if t else (0, 0)

    def tables(self, field):
        start, count = self.vector(field)
        return [Table(self.data, p + struct.unpack_from("<I", self.data, p)[0])
                for p in range(start, start + 4 * count, 4)]

    def text(self, field):
        start, count = self.vector(field)
        return self.data[start:start + count].decode("utf-8", "replace")


class Glb:
    def __init__(self):
        self.bin = bytearray()
        self.json = {"asset": {"version": "2.0", "generator": "sfb2glb"}, "scene": 0,
                     "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "meshes": [{"primitives": []}],
                     "accessors": [], "bufferViews": [], "materials": []}

    def view(self, data, target=None):
        self.bin += b"\0" * (-len(self.bin) % 4)
        view = {"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(data)}
        if target:
            view["target"] = target
        self.bin += data
        self.json["bufferViews"].append(view)
        return len(self.json["bufferViews"]) - 1

    def accessor(self, rows, kind, bounds=False):
        size = {"VEC2": 2, "VEC3": 3, "VEC4": 4}[kind]
        data = struct.pack(f"<{len(rows) * size}f", *(v for row in rows for v in row))
        a = {"bufferView": self.view(data, 34962), "componentType": 5126, "count": len(rows), "type": kind}
        if bounds:
            # As stored: 32-bit floats.
            f32 = [struct.unpack_from(f"<{size}f", data, i * size * 4) for i in range(len(rows))]
            a["min"] = [min(r[i] for r in f32) for i in range(size)]
            a["max"] = [max(r[i] for r in f32) for i in range(size)]
        self.json["accessors"].append(a)
        return len(self.json["accessors"]) - 1

    def indices(self, data, fmt, count):
        self.json["accessors"].append({"bufferView": self.view(data, 34963), "count": count, "type": "SCALAR",
                                       "componentType": 5123 if fmt == "H" else 5125})
        return len(self.json["accessors"]) - 1

    def texture(self, data, name):
        mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
        for key in ("images", "textures"):
            self.json.setdefault(key, [])
        self.json["images"].append({"bufferView": self.view(data), "mimeType": mime, "name": name})
        self.json["textures"].append({"source": len(self.json["images"]) - 1})
        return len(self.json["textures"]) - 1

    def write(self, path):
        self.bin += b"\0" * (-len(self.bin) % 4)
        self.json["buffers"] = [{"byteLength": len(self.bin)}]
        text = json.dumps(self.json, separators=(",", ":")).encode()
        text += b" " * (-len(text) % 4)
        with open(path, "wb") as f:
            f.write(struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(text) + 8 + len(self.bin)))
            f.write(struct.pack("<I4s", len(text), b"JSON") + text)
            f.write(struct.pack("<I4s", len(self.bin), b"BIN\0") + bytes(self.bin))


def parameters(material):
    """Returns the values and the sampler names of a material."""
    values, samplers = {}, {}
    for p in material.tables(4):
        init = p.table(6)
        content = init.table(6) if init else None
        kind = init.value(4, "b") if init else 0
        if content and kind in VALUES:
            values[p.text(4)] = [content.value(4 + 2 * i, c) for i, c in enumerate(VALUES[kind])]
        elif content and kind == SAMPLER:
            samplers[p.text(4)] = content.text(4)
    return values, samplers


def compiled(bundle, material):
    """Returns the name, the shading model and the blending mode of the compiled Filament material."""
    start, size = bundle.tables(10)[material.value(6, "B")].vector(4)
    data, chunks, i = bundle.data[start:start + size], {}, 0
    while i + 12 <= size:
        length = struct.unpack_from("<I", data, i + 8)[0]
        chunks.setdefault(data[i:i + 8][::-1], data[i + 12:i + 12 + length])
        i += 12 + length
    name = chunks.get(b"MAT_NAME", b"").rstrip(b"\0").decode("utf-8", "replace")
    return name, chunks.get(b"MAT_SHAD", b"\1")[0], chunks.get(b"MAT_BLEN", b"\0")[0]


def convert_material(glb, bundle, material, textures, warn):
    values, samplers = parameters(material)
    source, shading, blending = compiled(bundle, material)
    known = {"baseColor", "baseColorMap", "diffuseColor", "metallicRoughness", "normal", "normalMap",
             "occlusion", "emissive"}

    def number(*names):
        return next((values[n] for n in names if n in values), None)

    def image(*names):
        return next((textures[samplers[n]] for n in names if samplers.get(n) in textures), None)

    pbr = {}
    color = number("baseColorFactor", "baseColorTint", "baseColor", "diffuseColorFactor") or [1, 1, 1, 1]
    color = (color + [1, 1, 1, 1])[:4] if len(color) == 4 else color[:3] + [1]
    opacity = number("opacity")
    if opacity and len(opacity) == 1:
        color[3] *= opacity[0]
    pbr["baseColorFactor"] = [min(1.0, max(0.0, c)) for c in color]
    pbr["metallicFactor"] = min(1.0, max(0.0, (number("metallicFactor", "metallic") or [0])[0]))
    pbr["roughnessFactor"] = min(1.0, max(0.0, (number("roughnessFactor", "roughness") or [1])[0]))
    result = {"name": material.text(8) or "material", "pbrMetallicRoughness": pbr, "doubleSided": True}
    if image("baseColor", "baseColorMap", "diffuseColor") is not None:
        pbr["baseColorTexture"] = {"index": image("baseColor", "baseColorMap", "diffuseColor")}
    if image("metallicRoughness") is not None:
        pbr["metallicRoughnessTexture"] = {"index": image("metallicRoughness")}
    if image("normal", "normalMap") is not None:
        result["normalTexture"] = {"index": image("normal", "normalMap")}
    if image("occlusion") is not None:
        result["occlusionTexture"] = {"index": image("occlusion")}
    if image("emissive") is not None:
        result["emissiveTexture"] = {"index": image("emissive")}
    emissive = number("emissiveFactor", "emissive")
    if emissive and len(emissive) >= 3 and any(emissive[:3]):
        result["emissiveFactor"] = [min(1.0, max(0.0, c)) for c in emissive[:3]]
    if blending == MASKED:
        result["alphaMode"] = "MASK"
    elif blending in (TRANSPARENT, FADE):
        result["alphaMode"] = "BLEND"
    if shading == UNLIT:
        result["extensions"] = {"KHR_materials_unlit": {}}
        glb.json["extensionsUsed"] = ["KHR_materials_unlit"]
    if source not in STOCK:
        warn(f"material '{result['name']}' is a custom one ('{source}'): only its colors and textures are converted")
    for name in sorted(n for n in set(samplers) - known if not samplers[n].startswith("%")):
        warn(f"material '{result['name']}': texture '{name}' is not converted")
    return result


def convert(path):
    """Writes the .glb file, and returns its path and the list of warnings."""
    with open(path, "rb") as f:
        data = f.read()
    if data[4:8] != b"RBUN":
        raise ValueError("not a Sceneform binary (.sfb) file")
    bundle = Table(data, struct.unpack_from("<I", data, 0)[0])
    model = bundle.table(6)
    levels = model.tables(6) if model else []
    if not levels:
        raise ValueError("the file holds no model")
    mesh, warnings, glb = levels[0], [], Glb()
    warn = warnings.append

    start, count = mesh.vector(14)
    attributes = [struct.unpack_from("<ii", data, start + 8 * i) for i in range(count)]
    layout, stride = {}, 0
    for usage, kind in attributes:
        layout[usage] = (stride, FORMATS[kind])
        stride += struct.calcsize("<" + FORMATS[kind])
    start, size = mesh.vector(4)
    vertices = data[start:start + size]
    total = size // stride

    def column(usage):
        offset, fmt = layout[usage]
        s = struct.Struct("<" + fmt)
        return [s.unpack_from(vertices, i * stride + offset) for i in range(total)]

    shared = {"POSITION": glb.accessor([p[:3] for p in column(POSITION)], "VEC3", bounds=True)}
    if ORIENTATION in layout:
        # Filament stores the normal and the tangent as one quaternion.
        normals = []
        for x, y, z, w in column(ORIENTATION):
            n = (2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y))
            length = sum(c * c for c in n) ** 0.5 or 1.0
            normals.append(tuple(c / length for c in n))
        shared["NORMAL"] = glb.accessor(normals, "VEC3")
    if TEXCOORD in layout:
        # Sceneform materials count V from the bottom of the image, glTF from the top.
        shared["TEXCOORD_0"] = glb.accessor([(u, 1 - v) for u, v in column(TEXCOORD)], "VEC2")

    materials = bundle.tables(8)
    tinted = [parameters(m)[0].get("vertex_color_enabled") == [1] for m in materials]
    colored = shared
    if COLOR in layout and any(tinted):
        # glTF always applies vertex colors: give them only to the materials that use them.
        top = 255 if layout[COLOR][1] == "BBBB" else 1
        colors = glb.accessor([[c / top for c in color] for color in column(COLOR)], "VEC4")
        colored = {**shared, "COLOR_0": colors}

    textures = {}
    for sampler in bundle.tables(14):
        start, size = sampler.vector(8)
        image, name = data[start:start + size], sampler.text(4)
        if name.startswith("%") and name.endswith("_PLACEHOLDER%"):
            continue  # A one-pixel image that stands for "no texture".
        if image[:4] == b"\x89PNG" or image[:2] == b"\xff\xd8":
            textures[name] = glb.texture(image, name)
        elif size:
            warn(f"texture '{name}' is neither PNG nor JPEG, it is not converted")
    for material in materials:
        glb.json["materials"].append(convert_material(glb, bundle, material, textures, warn))

    fmt, (start, count) = ("I", mesh.vector(8)) if mesh.vector(8)[1] else ("H", mesh.vector(6))
    width = struct.calcsize(fmt)
    first_range, ranges = mesh.vector(10)
    for i in range(ranges):
        begin, end = struct.unpack_from("<II", data, first_range + 8 * i)
        if end <= begin:
            continue
        primitive = {"attributes": shared, "indices": glb.indices(data[start + begin * width:start + end * width], fmt, end - begin)}
        if i < len(materials):
            primitive["material"] = i
            primitive["attributes"] = colored if tinted[i] else shared
        glb.json["meshes"][0]["primitives"].append(primitive)

    transform = bundle.table(22)
    if transform and transform.value(4, "f"):
        node, scale = glb.json["nodes"][0], transform.value(4, "f")
        node["scale"] = [scale] * 3
        if transform.offset(6):
            node["translation"] = list(struct.unpack_from("<fff", data, transform.pos + transform.offset(6)))
    if bundle.vector(20)[1]:
        warn("animations are not converted")
    if mesh.vector(20)[1] > 1:
        warn("the skeleton is not converted, the model keeps its rest pose")
    if not materials:
        del glb.json["materials"]
    out = os.path.splitext(path)[0] + ".glb"
    glb.write(out)
    return out, warnings


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if len(sys.argv) > 1 else 2
    failed = 0
    for path in sys.argv[1:]:
        try:
            out, warnings = convert(path)
            print(f"{path} -> {out}")
            for w in warnings:
                print(f"  warning: {w}")
        except (OSError, ValueError, KeyError, IndexError, struct.error) as e:
            failed += 1
            print(f"{path}: failed, {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
