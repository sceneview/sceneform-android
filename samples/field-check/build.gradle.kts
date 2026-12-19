plugins {
    id("com.android.application")
}

android {
    compileSdk = libs.versions.compileSdkVersion.get().toInt()
    namespace = "com.google.ar.sceneform.samples.fieldcheck"
    defaultConfig {
        applicationId = "com.google.ar.sceneform.samples.fieldcheck"
        minSdk = libs.versions.minimumSdkVersion.get().toInt()
        targetSdk = libs.versions.targetSdkVersion.get().toInt()
        versionCode = 1
        versionName = "1.0"
    }
    flavorDimensions += "library"
    productFlavors {
        create("published") { dimension = "library"; applicationIdSuffix = ".published" }
        create("candidate") { dimension = "library"; applicationIdSuffix = ".candidate" }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation(libs.androidx.appcompat)
    "publishedImplementation"("com.gorisse.thomas.sceneform:sceneform:1.24.0")
    "candidateImplementation"(project(":sceneform"))
}
