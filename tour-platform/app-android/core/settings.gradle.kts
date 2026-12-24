// Lets the shared logic be built and tested by itself, without the Android SDK:
//
//     ./gradlew -p core test
//
// When the whole project is opened (Android Studio, or ./gradlew from the folder above)
// this file is not used; ../settings.gradle.kts is.

pluginManagement {
    repositories {
        mavenCentral()
        gradlePluginPortal()
    }
    plugins {
        // Keep in step with ../gradle/libs.versions.toml
        id("org.jetbrains.kotlin.jvm") version "2.2.0"
        id("org.jetbrains.kotlin.plugin.serialization") version "2.2.0"
        id("ru.vyarus.animalsniffer") version "2.0.1"
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        mavenCentral()
    }
    versionCatalogs {
        create("libs") {
            from(files("../gradle/libs.versions.toml"))
        }
    }
}

rootProject.name = "mantis-field-core"
