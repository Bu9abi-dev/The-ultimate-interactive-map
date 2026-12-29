pluginManagement {
    repositories {
        google()
        mavenCentral()  // Chaquopy
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "catlas"
include(":app")
