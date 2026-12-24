import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("org.jetbrains.kotlin.jvm")
    id("org.jetbrains.kotlin.plugin.serialization")
    id("ru.vyarus.animalsniffer")
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
        freeCompilerArgs.add("-Xjdk-release=17")
        allWarningsAsErrors.set(true)
    }
}

dependencies {
    api(libs.okhttp)
    api(libs.kotlinx.serialization.json)

    testImplementation(libs.junit.jupiter)
    testRuntimeOnly(libs.junit.launcher)

    // This module runs on phones: fail the build if it uses anything Android 8.0 (API 26,
    // the app's minimum) does not have.
    signature(variantOf(libs.android.api26.signature) { artifactType("signature") })
}

animalsniffer {
    sourceSets = listOf(project.sourceSets.main.get())
}

tasks.test {
    useJUnitPlatform()
    // Small on purpose: the upload test sends a file several times this size, which only
    // passes if files are streamed and never held in memory.
    maxHeapSize = "96m"
    // The pipeline folder, so the tests can hand the files they write to the real Python reader.
    systemProperty("mantis.pipeline", rootDir.resolve(if (rootProject.name == "mantis-field-core") "../../pipeline" else "../pipeline").canonicalPath)
    // File names on phones are UTF-8. Make the test JVM treat them the same way, whatever this machine's language.
    environment("LC_ALL", "C.UTF-8")
    // Test files go under build/, not into the machine's shared temporary folder.
    val scratch = layout.buildDirectory.dir("tmp/tests").get().asFile
    systemProperty("java.io.tmpdir", scratch.absolutePath)
    doFirst { scratch.mkdirs() }
    testLogging {
        events("failed", "skipped")
        showStandardStreams = false
        exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL
    }
}
