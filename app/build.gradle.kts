plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

android {
    namespace = "com.djb.aievo"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.djb.aievo"
        minSdk = 24
        targetSdk = 34
        versionCode = 1
        versionName = "1.0"

        // Base URL of the AI EVO backend. The default points to the cloud
        // preview of the sandbox where the core runs. Change at runtime via
        // the app's settings field without rebuilding.
        buildConfigField("String", "AIEVO_BASE_URL", "\"https://8000-iv954r8t61q8a9mhbo7ln.e2b.app\"")
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        buildConfig = true
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.appcompat)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.viewmodel)
    implementation(libs.androidx.activity)
    implementation(libs.retrofit)
    implementation(libs.retrofit.converter)
    implementation(libs.okhttp)
    implementation(libs.okhttp.logging)
    implementation(libs.coroutines)
}
