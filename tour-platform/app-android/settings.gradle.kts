// Mantis Tours field app.
//
//   :core  plain Kotlin, no Android. Camera control, job files, upload. Has the tests.
//   :app   the Android app (Jetpack Compose).
//
// This build needs the Android SDK. To build and test only :core on a machine without
// it, run Gradle inside the core folder instead:  ./gradlew -p core test

pluginManagement {
    repositories {
        google {
            content {
                includeGroupByRegex("com\\.android.*")
                includeGroupByRegex("com\\.google.*")
                includeGroupByRegex("androidx.*")
            }
        }
        mavenCentral()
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

rootProject.name = "mantis-field"
include(":core")
include(":app")
