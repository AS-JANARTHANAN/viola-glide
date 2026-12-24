import java.util.Properties

plugins { id("com.android.application") }

// The release key stays outside the repository: VIOLA_KEYSTORE names a file with storeFile, storePassword, keyAlias, keyPassword.
val signing = System.getenv("VIOLA_KEYSTORE")?.let { path -> Properties().apply { file(path).inputStream().use { load(it) } } }

android {
    namespace = "app.viola.phone"
    compileSdk = 36
    defaultConfig {
        applicationId = "app.viola.phone"
        minSdk = 26
        targetSdk = 36
        versionCode = 11
        versionName = "1.10"
    }
    signingConfigs {
        if (signing != null) create("release") {
            storeFile = file(signing.getProperty("storeFile"))
            storePassword = signing.getProperty("storePassword")
            keyAlias = signing.getProperty("keyAlias")
            keyPassword = signing.getProperty("keyPassword")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("com.squareup.okhttp3:okhttp:4.12.0")  // the link to the PC
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")  // the camera that reads the pairing code
    implementation("androidx.core:core:1.9.0")  // the scanner needs it to ask for the camera, but doesn't bring it along
    testImplementation("junit:junit:4.13.2")
}
