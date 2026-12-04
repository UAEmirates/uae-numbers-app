plugins { id("com.android.application") }

android {
    namespace = "ae.numbers.app"
    compileSdk = 36
    defaultConfig {
        applicationId = "ae.numbers.app"
        minSdk = 26
        targetSdk = 36
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = "1." + (System.getenv("GITHUB_RUN_NUMBER") ?: "0")
    }
    signingConfigs {
        // Fixed, non-secret key kept in the repo so every build can install over the previous one.
        getByName("debug") {
            storeFile = file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            // The Play bundle is built unsigned (UNSIGNED_BUNDLE=1) and signed with the private upload key outside the public repo.
            signingConfig = if (System.getenv("UNSIGNED_BUNDLE") != null) null else signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
