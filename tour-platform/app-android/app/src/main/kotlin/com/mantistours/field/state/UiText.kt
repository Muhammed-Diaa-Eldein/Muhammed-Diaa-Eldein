package com.mantistours.field.state

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import android.content.Context
import com.mantistours.field.R
import com.mantistours.field.core.camera.CameraException
import com.mantistours.field.core.camera.CameraProblem
import com.mantistours.field.core.upload.OfficeException
import com.mantistours.field.core.upload.OfficeProblem

/** A text chosen where there is no screen at hand; turned into words when shown. */
class UiText(@param:StringRes val id: Int, vararg val args: Any) {
    fun resolve(context: Context): String = context.getString(id, *args)

    override fun equals(other: Any?): Boolean = other is UiText && other.id == id && other.args.contentEquals(args)

    override fun hashCode(): Int = 31 * id + args.contentHashCode()
}

@Composable
fun UiText.text(): String = stringResource(id, *args)

/** What to tell the operator when the camera says no. */
fun cameraMessage(error: Throwable): UiText = when (error) {
    is CameraException -> when (error.problem) {
        CameraProblem.NOT_REACHABLE -> UiText(if (error.code == CameraLink.NO_WIFI) R.string.err_cam_no_wifi else R.string.err_cam_unreachable)
        CameraProblem.NOT_A_CAMERA -> UiText(R.string.err_cam_not_camera)
        CameraProblem.NOT_ACTIVATED -> UiText(R.string.err_cam_not_activated)
        CameraProblem.NOT_READY -> UiText(R.string.err_cam_not_ready)
        CameraProblem.NO_CARD -> UiText(R.string.cam_card_missing)
        CameraProblem.CARD_FULL -> UiText(R.string.cam_card_full)
        CameraProblem.TOOK_TOO_LONG -> UiText(R.string.err_cam_too_long)
        CameraProblem.UNEXPECTED_ANSWER -> UiText(R.string.err_cam_unexpected)
        CameraProblem.REFUSED -> UiText(R.string.err_cam_refused, error.code ?: error.message.orEmpty())
    }
    else -> UiText(R.string.err_cam_refused, error.message ?: error.javaClass.simpleName)
}

/** What to tell the operator when the office says no. [file] is the file being sent, if any. */
fun officeMessage(error: Throwable, file: String = ""): UiText = when (error) {
    is OfficeException -> when (error.problem) {
        OfficeProblem.NOT_REACHABLE, OfficeProblem.BUSY -> UiText(R.string.err_office_unreachable)
        OfficeProblem.WRONG_LOGIN -> UiText(R.string.signin_error_wrong)
        OfficeProblem.SIGNED_OUT -> UiText(R.string.err_office_signin)
        OfficeProblem.NOT_ALLOWED -> UiText(R.string.err_office_not_allowed)
        OfficeProblem.DIFFERENT_FILE -> UiText(R.string.err_office_different, file)
        OfficeProblem.CHECKSUM -> UiText(R.string.err_office_checksum, file)
        OfficeProblem.NOT_FOUND, OfficeProblem.REFUSED, OfficeProblem.UNEXPECTED_ANSWER ->
            UiText(R.string.err_office_other, error.message.orEmpty())
    }
    is java.io.IOException -> UiText(R.string.err_file_unreadable, error.message ?: file)
    else -> UiText(R.string.err_office_other, error.message ?: error.javaClass.simpleName)
}
