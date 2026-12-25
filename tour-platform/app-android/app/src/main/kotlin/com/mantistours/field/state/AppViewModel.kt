package com.mantistours.field.state

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.mantistours.field.MantisApp
import com.mantistours.field.R
import com.mantistours.field.core.job.JobStore
import com.mantistours.field.core.job.MarksSetting
import com.mantistours.field.core.job.Names
import com.mantistours.field.core.upload.OfficeApi
import com.mantistours.field.core.upload.OfficeException
import com.mantistours.field.core.upload.OfficeProblem
import com.mantistours.field.core.upload.RemoteJob
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException

/** Where the person is in the app. */
sealed class Screen {
    data object SignIn : Screen()
    data object Jobs : Screen()
    data object NewJob : Screen()
    data class Job(val dir: String) : Screen()
    data object Settings : Screen()
    data object ClockCard : Screen()
}

data class Account(val server: String, val email: String, val signedIn: Boolean)

data class SignInUi(val busy: Boolean = false, val error: UiText? = null)

data class JobsUi(
    val loading: Boolean = true,
    val onPhone: List<JobStore.Summary> = emptyList(),
    /** Jobs the office has that are not on this phone. Null while not asked or not reachable. */
    val atOffice: List<RemoteJob>? = null,
    val officeFailed: Boolean = false,
)

data class NewJobUi(
    val clientError: UiText? = null,
    val apartmentError: UiText? = null,
    val failure: UiText? = null,
    /** Set when a job with these two names is already on the phone. */
    val existingDir: String? = null,
)

/** Sign-in, the list of jobs and moving between screens. */
class AppViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as MantisApp
    private val settings = app.settings

    private val stack = MutableStateFlow(
        if (settings.welcomed || settings.token != null) listOf<Screen>(Screen.Jobs) else listOf<Screen>(Screen.SignIn),
    )
    val screens: StateFlow<List<Screen>> get() = stack

    private val accountState = MutableStateFlow(readAccount())
    val account: StateFlow<Account> get() = accountState

    private val signInState = MutableStateFlow(SignInUi())
    val signIn: StateFlow<SignInUi> get() = signInState

    private val jobsState = MutableStateFlow(JobsUi())
    val jobs: StateFlow<JobsUi> get() = jobsState

    private val newJobState = MutableStateFlow(NewJobUi())
    val newJob: StateFlow<NewJobUi> get() = newJobState

    private fun readAccount() = Account(settings.serverAddress, settings.email, settings.token != null)

    // ---------------------------------------------------------------- moving around

    fun open(screen: Screen) {
        if (screen is Screen.NewJob) newJobState.value = NewJobUi()
        if (screen is Screen.SignIn) signInState.value = SignInUi()
        stack.update { if (it.lastOrNull() == screen) it else it + screen }
    }

    /** False when there is nowhere to go back to (the system then closes the app). */
    fun back(): Boolean {
        val now = stack.value
        if (now.size <= 1) return false
        stack.value = now.dropLast(1)
        if (stack.value.last() is Screen.Jobs) refreshJobs()
        accountState.value = readAccount()
        return true
    }

    // ---------------------------------------------------------------- sign in

    fun signIn(server: String, email: String, password: String, remember: Boolean) {
        val office = OfficeApi.parseAddress(server)
        if (office == null) {
            signInState.value = SignInUi(error = UiText(R.string.signin_error_address))
            return
        }
        if (email.isBlank() || password.isEmpty()) {
            signInState.value = SignInUi(error = UiText(R.string.signin_error_fields))
            return
        }
        signInState.value = SignInUi(busy = true)
        viewModelScope.launch {
            // Null when it worked, otherwise what went wrong.
            val failure: OfficeException? = withContext(Dispatchers.IO) {
                // Sign-in happens on whichever network reaches the office, like the upload itself.
                val route = app.router.routeToOffice(office, wifiOnly = false)
                    ?: return@withContext OfficeException(OfficeProblem.NOT_REACHABLE, "The office did not answer")
                try {
                    val session = OfficeApi(office, route.http).login(email.trim(), password)
                    settings.serverAddress = office.toString()
                    settings.email = email.trim()
                    settings.role = session.role
                    settings.remember = remember
                    settings.token = session.token
                    settings.welcomed = true
                    null
                } catch (e: OfficeException) {
                    e
                } finally {
                    route.close()
                }
            }
            if (failure == null) {
                signInState.value = SignInUi()
                accountState.value = readAccount()
                // Back to where the person came from (the Send step, Settings) or on to the jobs.
                if (stack.value.size > 1) stack.update { it.dropLast(1) } else stack.value = listOf(Screen.Jobs)
                refreshJobs()
            } else {
                signInState.value = SignInUi(
                    error = when (failure.problem) {
                        OfficeProblem.WRONG_LOGIN -> UiText(R.string.signin_error_wrong)
                        OfficeProblem.NOT_REACHABLE, OfficeProblem.BUSY -> UiText(R.string.signin_error_unreachable)
                        else -> UiText(R.string.signin_error_other, failure.message.orEmpty())
                    },
                )
            }
        }
    }

    fun skipSignIn() {
        settings.welcomed = true
        if (stack.value.size > 1) stack.update { it.dropLast(1) } else stack.value = listOf(Screen.Jobs)
    }

    fun signOut() {
        settings.token = null
        accountState.value = readAccount()
        jobsState.update { it.copy(atOffice = null, officeFailed = false) }
    }

    // ---------------------------------------------------------------- jobs

    fun refreshJobs() {
        viewModelScope.launch {
            val local = withContext(Dispatchers.IO) { app.store.list() }
            jobsState.update { it.copy(loading = false, onPhone = local) }

            val office = OfficeApi.parseAddress(settings.serverAddress)
            val token = settings.token
            if (office == null || token == null) return@launch
            val remote = withContext(Dispatchers.IO) {
                val route = app.router.routeToOffice(office, wifiOnly = false) ?: return@withContext null
                try {
                    OfficeApi(office, route.http, token).jobs()
                } catch (_: OfficeException) {
                    null
                } finally {
                    route.close()
                }
            }
            val here = local.map { it.client to it.apartment }.toSet()
            jobsState.update { it.copy(atOffice = remote?.filter { job -> (job.client to job.apartment) !in here }, officeFailed = remote == null) }
        }
    }

    /** Checks the two names and makes the job folder. Opens the job when it worked. */
    fun createJob(client: String, apartment: String, title: String) {
        fun problem(text: String): UiText? = when (Names.problem(text)) {
            Names.Problem.EMPTY -> UiText(R.string.newjob_error_name)
            Names.Problem.TOO_LONG -> UiText(R.string.newjob_error_long)
            null -> null
        }
        val clientError = problem(client)
        val apartmentError = problem(apartment)
        if (clientError != null || apartmentError != null) {
            newJobState.value = NewJobUi(clientError, apartmentError)
            return
        }
        viewModelScope.launch {
            val outcome = withContext(Dispatchers.IO) {
                try {
                    if (app.store.exists(client, apartment)) {
                        NewJobUi(existingDir = app.store.dirFor(client, apartment).path)
                    } else {
                        val job = app.store.create(client, apartment, title.trim(), app.clock, app.appLabel, app.phoneLabel)
                        job.update { it.copy(marks = MarksSetting(base = settings.marksBase)) }
                        job.dir.path
                    }
                } catch (e: IOException) {
                    NewJobUi(failure = UiText(R.string.newjob_error_create, e.message.orEmpty()))
                } catch (e: IllegalArgumentException) {
                    // A name the phone's storage cannot write as a folder name.
                    NewJobUi(failure = UiText(R.string.newjob_error_create, e.message.orEmpty()))
                }
            }
            when (outcome) {
                is NewJobUi -> newJobState.value = outcome
                is String -> {
                    // The new job takes the place of the form, so Back leads to the list.
                    stack.update { it.dropLast(1) + Screen.Job(outcome) }
                }
            }
        }
    }

    fun openExisting(dir: String) {
        stack.update { it.dropLast(1) + Screen.Job(dir) }
    }

    init {
        refreshJobs()
    }
}
