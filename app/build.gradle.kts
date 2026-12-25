plugins {
    id("com.android.application")
}

android {
    namespace = "com.overmind.browser"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.overmind.browser"
        minSdk = 23
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }
}
