package com.mantistours.field.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** The same colours as the web viewer, so the phone app and the tour feel like one product. */
object Brand {
    val Ink = Color(0xFF0A1512)          // page background
    val Bottle = Color(0xFF10221D)       // cards
    val Moss = Color(0xFF1A342C)         // raised parts, fields
    val Line = Color(0xFF2B4A40)         // thin lines
    val Leaf = Color(0xFFEEF3E6)         // text
    val LeafDim = Color(0xFFB3C1B0)      // second-rank text
    val Mantis = Color(0xFFA6DC5F)       // the one accent: what to tap next, what went well
    val Amber = Color(0xFFF2B04A)        // needs attention
    val Clay = Color(0xFFE8826B)         // went wrong
}

private val Colors = darkColorScheme(
    primary = Brand.Mantis,
    onPrimary = Brand.Ink,
    primaryContainer = Brand.Moss,
    onPrimaryContainer = Brand.Leaf,
    secondary = Brand.LeafDim,
    onSecondary = Brand.Ink,
    secondaryContainer = Brand.Moss,
    onSecondaryContainer = Brand.Leaf,
    tertiary = Brand.Amber,
    onTertiary = Brand.Ink,
    background = Brand.Ink,
    onBackground = Brand.Leaf,
    surface = Brand.Ink,
    onSurface = Brand.Leaf,
    surfaceVariant = Brand.Moss,
    onSurfaceVariant = Brand.LeafDim,
    surfaceContainerLowest = Brand.Ink,
    surfaceContainerLow = Brand.Bottle,
    surfaceContainer = Brand.Bottle,
    surfaceContainerHigh = Brand.Moss,
    surfaceContainerHighest = Brand.Moss,
    outline = Brand.Line,
    outlineVariant = Brand.Line,
    error = Brand.Clay,
    onError = Brand.Ink,
)

// The phone's own font: it has good Arabic and Latin shapes on every Android phone, and
// costs nothing to ship. Sizes are a step larger than usual: this app is read at arm's
// length, outdoors.
private val Type = Typography(
    displayLarge = TextStyle(fontSize = 96.sp, lineHeight = 104.sp, fontWeight = FontWeight.Light),
    headlineMedium = TextStyle(fontSize = 28.sp, lineHeight = 36.sp, fontWeight = FontWeight.SemiBold),
    titleLarge = TextStyle(fontSize = 22.sp, lineHeight = 30.sp, fontWeight = FontWeight.SemiBold),
    titleMedium = TextStyle(fontSize = 18.sp, lineHeight = 26.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 17.sp, lineHeight = 26.sp),
    bodyMedium = TextStyle(fontSize = 15.sp, lineHeight = 23.sp),
    bodySmall = TextStyle(fontSize = 13.sp, lineHeight = 20.sp),
    labelLarge = TextStyle(fontSize = 17.sp, lineHeight = 24.sp, fontWeight = FontWeight.SemiBold),
    labelMedium = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, fontWeight = FontWeight.Medium),
    labelSmall = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.Medium),
)

private val Rounded = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(18.dp),
    large = RoundedCornerShape(24.dp),
    extraLarge = RoundedCornerShape(32.dp),
)

/** Always dark: it is easier on the eyes on site and it is the look of the tours themselves. */
@Composable
fun MantisTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = Colors, typography = Type, shapes = Rounded, content = content)
}
