plugins {
 id("com.android.application")
 id("org.jetbrains.kotlin.android")
 id("org.jetbrains.kotlin.plugin.compose")
}
android {
 namespace="com.athena.android"
 compileSdk=35
 defaultConfig { applicationId="com.athena.tablet"; minSdk=26; targetSdk=35; versionCode=1; versionName="0.4.0" }
 buildFeatures { compose=true }
 signingConfigs {
  if (System.getenv("ATHENA_KEYSTORE_PATH") != null) {
   create("release") {
    storeFile=file(System.getenv("ATHENA_KEYSTORE_PATH")!!)
    storePassword=System.getenv("ATHENA_KEYSTORE_PASSWORD")
    keyAlias=System.getenv("ATHENA_KEY_ALIAS")
    keyPassword=System.getenv("ATHENA_KEY_PASSWORD")
   }
  }
 }
 buildTypes {
  release {
   if (System.getenv("ATHENA_KEYSTORE_PATH") != null) signingConfig=signingConfigs.getByName("release")
   isMinifyEnabled=false
  }
 }
 compileOptions { sourceCompatibility=JavaVersion.VERSION_17; targetCompatibility=JavaVersion.VERSION_17 }
 kotlinOptions { jvmTarget="17" }
}
dependencies {
 val composeBom=platform("androidx.compose:compose-bom:2024.10.01")
 implementation(composeBom); androidTestImplementation(composeBom)
 implementation("androidx.activity:activity-compose:1.9.3")
 implementation("androidx.compose.ui:ui"); implementation("androidx.compose.ui:ui-tooling-preview")
 implementation("androidx.compose.material3:material3"); implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
 debugImplementation("androidx.compose.ui:ui-tooling")
}
