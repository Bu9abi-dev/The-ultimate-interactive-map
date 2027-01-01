plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// The build passes -PcatlasVersion=0.N, the same number it writes into ultimap/version.py. N alone is the versionCode: it may never go down
val catlasVersion = (findProperty("catlasVersion") as String?) ?: "0.1.0"
// Genshin itself needs a 64-bit ARM device. x86_64 is for the emulator the build tests on.
val abis = ((findProperty("abis") as String?) ?: "arm64-v8a").split(",")

android {
    namespace = "dev.bu9abi.catlas"
    compileSdk = 35

    defaultConfig {
        applicationId = "dev.bu9abi.catlas"
        minSdk = 26  // picture-in-picture and the overlay window type the badge uses
        targetSdk = 34
        versionCode = catlasVersion.substringAfterLast('.').toInt()
        versionName = catlasVersion
        ndk { abiFilters += abis }
    }

    // Full: like the PC app. Lite: lighter tracking for weaker devices (ultimap/droid.py, TrackService). Both install side by side.
    flavorDimensions += "weight"
    productFlavors {
        create("full")
        create("lite") {
            applicationIdSuffix = ".lite"
            versionNameSuffix = " Lite"
        }
    }

    signingConfigs {
        // The same key for every build, or Android refuses to update an installed copy. The build has it as a secret.
        val store = System.getenv("CATLAS_KEYSTORE")
        if (store != null) create("release") {
            storeFile = file(store)
            storePassword = System.getenv("CATLAS_KEYSTORE_PASSWORD")
            keyAlias = "catlas"
            keyPassword = System.getenv("CATLAS_KEYSTORE_PASSWORD")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false  // Python calls the Kotlin side by name
            signingConfig = signingConfigs.findByName("release")
        }
    }

    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

chaquopy {
    defaultConfig {
        version = "3.10"  // the newest Python that Chaquopy has OpenCV for
        pip {
            install("numpy==1.26.2")
            install("opencv-python==4.5.1.48")
            install("segno==1.6.6")  // the QR code for a second phone, as in requirements.txt
        }
    }
    sourceSets {
        getByName("main") {
            srcDir("../..")  // the PC app's own code, from the top of the repo; src/main/python has the stand-in for PySide6
            include("ultimap/**", "PySide6/**")
        }
    }
}
