plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val releaseKeystorePath = System.getenv("WA_KEYSTORE_PATH")
val releaseKeystoreFile = releaseKeystorePath?.let { file(it) }
val hasReleaseKeystore = releaseKeystoreFile != null &&
    releaseKeystoreFile.exists() &&
    !System.getenv("WA_KEYSTORE_PASSWORD").isNullOrEmpty() &&
    !System.getenv("WA_KEY_ALIAS").isNullOrEmpty() &&
    !System.getenv("WA_KEY_PASSWORD").isNullOrEmpty()

android {
    namespace = "io.github.centervil.watchassistant.wear"
    compileSdk = 34

    defaultConfig {
        applicationId = "io.github.centervil.watchassistant"
        minSdk = 30
        targetSdk = 34
        versionCode = System.getenv("WA_VERSION_CODE")?.toIntOrNull() ?: 1
        versionName = System.getenv("WA_VERSION_NAME")?.takeIf { it.isNotBlank() } ?: "0.1.0"
    }

    signingConfigs {
        if (hasReleaseKeystore) {
            create("release") {
                storeFile = releaseKeystoreFile
                storePassword = System.getenv("WA_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("WA_KEY_ALIAS")
                keyPassword = System.getenv("WA_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = if (hasReleaseKeystore) {
                signingConfigs.getByName("release")
            } else {
                signingConfigs.getByName("debug")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation(project(":core"))
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("com.google.android.gms:play-services-wearable:18.1.0")
    implementation("androidx.wear.tiles:tiles:1.4.0")
    implementation("androidx.wear.watchface:watchface-complications-data-source:1.2.1")
    implementation("androidx.concurrent:concurrent-futures:1.2.0")
}
