import 'package:flutter/material.dart';

/// True neutral monochrome palette (Linear / Raycast aesthetic) with semantic
/// signal dots reserved strictly for live status.
@immutable
class FleetPalette extends ThemeExtension<FleetPalette> {
  const FleetPalette({
    required this.canvas,
    required this.surface,
    required this.surfaceRaised,
    required this.surfaceRecessed,
    required this.border,
    required this.borderSubtle,
    required this.textPrimary,
    required this.textSecondary,
    required this.textTertiary,
    required this.primaryBg,
    required this.primaryFg,
    required this.signalGreen,
    required this.signalAmber,
    required this.signalRed,
    required this.signalViolet,
  });

  final Color canvas;
  final Color surface;
  final Color surfaceRaised;
  final Color surfaceRecessed;
  final Color border;
  final Color borderSubtle;
  final Color textPrimary;
  final Color textSecondary;
  final Color textTertiary;
  final Color primaryBg;
  final Color primaryFg;
  final Color signalGreen;
  final Color signalAmber;
  final Color signalRed;
  final Color signalViolet;

  static const FleetPalette dark = FleetPalette(
    canvas: Color(0xFF09090B),
    surface: Color(0xFF111113),
    surfaceRaised: Color(0xFF18181B),
    surfaceRecessed: Color(0xFF141417),
    border: Color(0xFF27272A),
    borderSubtle: Color(0xFF1E1E22),
    textPrimary: Color(0xFFFAFAFA),
    textSecondary: Color(0xFFA1A1AA),
    textTertiary: Color(0xFF71717A),
    primaryBg: Color(0xFFFAFAFA),
    primaryFg: Color(0xFF09090B),
    signalGreen: Color(0xFF22C55E),
    signalAmber: Color(0xFFF59E0B),
    signalRed: Color(0xFFEF4444),
    signalViolet: Color(0xFFA78BFA),
  );

  static const FleetPalette light = FleetPalette(
    canvas: Color(0xFFFFFFFF),
    surface: Color(0xFFFAFAFA),
    surfaceRaised: Color(0xFFFFFFFF),
    surfaceRecessed: Color(0xFFF4F4F5),
    border: Color(0xFFE4E4E7),
    borderSubtle: Color(0xFFEEEEEE),
    textPrimary: Color(0xFF09090B),
    textSecondary: Color(0xFF52525B),
    textTertiary: Color(0xFFA1A1AA),
    primaryBg: Color(0xFF09090B),
    primaryFg: Color(0xFFFFFFFF),
    signalGreen: Color(0xFF16A34A),
    signalAmber: Color(0xFFD97706),
    signalRed: Color(0xFFDC2626),
    signalViolet: Color(0xFF7C3AED),
  );

  static FleetPalette of(BuildContext context) {
    return Theme.of(context).extension<FleetPalette>() ??
        (Theme.of(context).brightness == Brightness.dark ? dark : light);
  }

  @override
  FleetPalette copyWith({
    Color? canvas,
    Color? surface,
    Color? surfaceRaised,
    Color? surfaceRecessed,
    Color? border,
    Color? borderSubtle,
    Color? textPrimary,
    Color? textSecondary,
    Color? textTertiary,
    Color? primaryBg,
    Color? primaryFg,
    Color? signalGreen,
    Color? signalAmber,
    Color? signalRed,
    Color? signalViolet,
  }) {
    return FleetPalette(
      canvas: canvas ?? this.canvas,
      surface: surface ?? this.surface,
      surfaceRaised: surfaceRaised ?? this.surfaceRaised,
      surfaceRecessed: surfaceRecessed ?? this.surfaceRecessed,
      border: border ?? this.border,
      borderSubtle: borderSubtle ?? this.borderSubtle,
      textPrimary: textPrimary ?? this.textPrimary,
      textSecondary: textSecondary ?? this.textSecondary,
      textTertiary: textTertiary ?? this.textTertiary,
      primaryBg: primaryBg ?? this.primaryBg,
      primaryFg: primaryFg ?? this.primaryFg,
      signalGreen: signalGreen ?? this.signalGreen,
      signalAmber: signalAmber ?? this.signalAmber,
      signalRed: signalRed ?? this.signalRed,
      signalViolet: signalViolet ?? this.signalViolet,
    );
  }

  @override
  FleetPalette lerp(ThemeExtension<FleetPalette>? other, double t) {
    if (other is! FleetPalette) return this;
    return FleetPalette(
      canvas: Color.lerp(canvas, other.canvas, t)!,
      surface: Color.lerp(surface, other.surface, t)!,
      surfaceRaised: Color.lerp(surfaceRaised, other.surfaceRaised, t)!,
      surfaceRecessed: Color.lerp(surfaceRecessed, other.surfaceRecessed, t)!,
      border: Color.lerp(border, other.border, t)!,
      borderSubtle: Color.lerp(borderSubtle, other.borderSubtle, t)!,
      textPrimary: Color.lerp(textPrimary, other.textPrimary, t)!,
      textSecondary: Color.lerp(textSecondary, other.textSecondary, t)!,
      textTertiary: Color.lerp(textTertiary, other.textTertiary, t)!,
      primaryBg: Color.lerp(primaryBg, other.primaryBg, t)!,
      primaryFg: Color.lerp(primaryFg, other.primaryFg, t)!,
      signalGreen: Color.lerp(signalGreen, other.signalGreen, t)!,
      signalAmber: Color.lerp(signalAmber, other.signalAmber, t)!,
      signalRed: Color.lerp(signalRed, other.signalRed, t)!,
      signalViolet: Color.lerp(signalViolet, other.signalViolet, t)!,
    );
  }
}

class FleetTheme {
  static const double radiusSm = 8;
  static const double radiusMd = 11;
  static const double radiusLg = 14;
  static const double maxContentWidth = 740;
  static const double mediumContentWidth = 900;
  static const double wideContentWidth = 1140;
  static const double railBreakpoint = 680;
  static const double twoColumnBreakpoint = 860;
  static const String monoFont = 'monospace';

  /// Responsive horizontal page padding: tighter on small phones, generous on
  /// tablets and desktops.
  static double pageHorizontalPadding(double availableWidth) {
    if (availableWidth < 420) return 14;
    if (availableWidth < 720) return 18;
    return 24;
  }

  static ThemeData light() => _build(Brightness.light, FleetPalette.light);
  static ThemeData dark() => _build(Brightness.dark, FleetPalette.dark);

  static ThemeData _build(Brightness brightness, FleetPalette p) {
    final isDark = brightness == Brightness.dark;
    final scheme = ColorScheme(
      brightness: brightness,
      primary: p.primaryBg,
      onPrimary: p.primaryFg,
      secondary: p.textSecondary,
      onSecondary: p.canvas,
      error: p.signalRed,
      onError: Colors.white,
      errorContainer: p.signalRed.withValues(alpha: isDark ? 0.16 : 0.10),
      onErrorContainer: isDark ? const Color(0xFFFCA5A5) : const Color(0xFF991B1B),
      surface: p.surface,
      onSurface: p.textPrimary,
      onSurfaceVariant: p.textSecondary,
      outline: p.border,
      outlineVariant: p.borderSubtle,
      surfaceContainerHighest: p.surfaceRecessed,
    );

    final base = Typography.material2021(
      platform: TargetPlatform.iOS,
    ).dense.apply(bodyColor: p.textPrimary, displayColor: p.textPrimary);

    final textTheme = base.copyWith(
      headlineSmall: base.headlineSmall?.copyWith(
        fontSize: 23,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.6,
        height: 1.2,
      ),
      titleLarge: base.titleLarge?.copyWith(
        fontSize: 19,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.4,
        height: 1.25,
      ),
      titleMedium: base.titleMedium?.copyWith(
        fontSize: 15,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.2,
        height: 1.35,
      ),
      titleSmall: base.titleSmall?.copyWith(
        fontSize: 13.5,
        fontWeight: FontWeight.w500,
        letterSpacing: -0.1,
      ),
      bodyMedium: base.bodyMedium?.copyWith(
        fontSize: 14,
        fontWeight: FontWeight.w400,
        height: 1.45,
      ),
      bodySmall: base.bodySmall?.copyWith(
        fontSize: 12.5,
        fontWeight: FontWeight.w400,
        height: 1.38,
        color: p.textSecondary,
        fontFeatures: const [FontFeature.tabularFigures()],
      ),
      labelMedium: base.labelMedium?.copyWith(
        fontSize: 12,
        fontWeight: FontWeight.w500,
        fontFeatures: const [FontFeature.tabularFigures()],
      ),
    );

    return ThemeData(
      useMaterial3: true,
      brightness: brightness,
      colorScheme: scheme,
      scaffoldBackgroundColor: p.canvas,
      textTheme: textTheme,
      extensions: [p],
      splashFactory: NoSplash.splashFactory,
      highlightColor: p.textPrimary.withValues(alpha: 0.04),
      hoverColor: p.textPrimary.withValues(alpha: 0.03),
      appBarTheme: AppBarTheme(
        backgroundColor: p.canvas,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleSpacing: 20,
        titleTextStyle: textTheme.titleLarge?.copyWith(color: p.textPrimary),
        iconTheme: IconThemeData(color: p.textSecondary, size: 20),
      ),
      dividerTheme: DividerThemeData(
        color: p.borderSubtle,
        thickness: 1,
        space: 1,
      ),
      dialogTheme: DialogThemeData(
        backgroundColor: p.surfaceRaised,
        surfaceTintColor: Colors.transparent,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(radiusLg),
          side: BorderSide(color: p.border),
        ),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: p.surfaceRaised,
        surfaceTintColor: Colors.transparent,
        showDragHandle: true,
        dragHandleColor: p.border,
        shape: RoundedRectangleBorder(
          borderRadius: const BorderRadius.vertical(top: Radius.circular(18)),
          side: BorderSide(color: p.border),
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        backgroundColor: p.primaryBg,
        contentTextStyle: TextStyle(
          color: p.primaryFg,
          fontSize: 13.5,
          fontWeight: FontWeight.w500,
        ),
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(radiusMd),
        ),
      ),
      switchTheme: SwitchThemeData(
        thumbColor: WidgetStateProperty.resolveWith(
          (s) => s.contains(WidgetState.selected) ? p.primaryFg : p.textTertiary,
        ),
        trackColor: WidgetStateProperty.resolveWith(
          (s) => s.contains(WidgetState.selected) ? p.primaryBg : p.surfaceRecessed,
        ),
        trackOutlineColor: WidgetStatePropertyAll(p.border),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: p.surfaceRecessed,
        hintStyle: TextStyle(color: p.textTertiary, fontSize: 14),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(radiusSm),
          borderSide: BorderSide(color: p.border),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(radiusSm),
          borderSide: BorderSide(color: p.border),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(radiusSm),
          borderSide: BorderSide(color: p.textPrimary, width: 1.2),
        ),
        contentPadding: const EdgeInsets.symmetric(
          horizontal: 12,
          vertical: 11,
        ),
      ),
    );
  }
}

class AdaptivePageBody extends StatelessWidget {
  const AdaptivePageBody({
    super.key,
    required this.child,
    this.maxWidth = FleetTheme.maxContentWidth,
  });

  final Widget child;
  final double maxWidth;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth),
        child: child,
      ),
    );
  }
}
