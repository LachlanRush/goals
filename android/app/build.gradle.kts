import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Everything that makes one app different from another lives in app.properties (and the icon in res/).
val app = Properties().apply { rootProject.file("app.properties").inputStream().use { load(it) } }
val keys = Properties().apply { rootProject.file("keystore.properties").takeIf { it.exists() }?.inputStream()?.use { load(it) } }
fun p(k: String): String = app.getProperty(k)?.trim() ?: error("app.properties: '$k' missing")
fun xml(s: String) = s.replace("&", "&amp;").replace("<", "&lt;").replace("'", "\\'").replace("\"", "\\\"")

android {
    namespace = "lachlan.securewebapp"
    compileSdk = 35

    defaultConfig {
        applicationId = p("applicationId")
        minSdk = 29
        targetSdk = 34          // 35 forces edge-to-edge
        versionCode = p("versionCode").toInt()
        versionName = p("versionName")
        buildConfigField("String", "START_URL", "\"${p("startUrl")}\"")
        buildConfigField("String", "EXTRA_HOSTS", "\"${app.getProperty("extraHosts", "").trim()}\"")
        resValue("string", "app_name", xml(p("appName")))
        resValue("color", "app_background", p("backgroundColor"))
    }

    signingConfigs {
        if (!keys.isEmpty) create("release") {
            storeFile = file(keys.getProperty("storeFile"))
            storePassword = keys.getProperty("storePassword")
            keyAlias = keys.getProperty("keyAlias")
            keyPassword = keys.getProperty("keyPassword")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            if (!keys.isEmpty) signingConfig = signingConfigs.getByName("release")
        }
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
