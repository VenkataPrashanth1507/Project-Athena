pluginManagement {
    repositories {
        maven("https://maven-central.storage-download.googleapis.com/maven2")
        google()
        gradlePluginPortal()
        mavenCentral()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        maven("https://maven-central.storage-download.googleapis.com/maven2")
        google()
        mavenCentral()
    }
}
rootProject.name = "AthenaAndroid"
include(":app")
