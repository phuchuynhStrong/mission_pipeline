import 'package:flutter/material.dart';

/// Design tokens and Material 3 light/dark themes for Fleet Hub Mobile.
///
/// Mode: Operate — restrained slate neutrals, one crisp cobalt accent for
/// primary actions and selection, state-rich semantic colors, single-source
/// elevation (subtle borders, no border+shadow stacking), tabular figures.
class FleetColors {
  static const Color accentLight = Color(0xFF2563EB);
  static const Color accentDark = Color(0xFF3B82F6);

  static const Color emerald = Color(0xFF10B981);
  static const Color emeraldDarkText = Color(0xFF065F46);
  static const Color emeraldLightText = Color(0xFF6EE7B7);

  static const Color amber = Color(0xFFF59E0B);
  static const Color amberDarkText = Color(0xFF92400E);
  static const Color amberLightText = Color(0xFFFCD34D);

  static const Color crimson = Color(0xFFEF4444);
  static const Color crimsonDarkText = Color(0xFF991B1B);
  static const Color crimsonLightText = Color(0xFFFCA5A5);

  static const Color slateMuted = Color(0xFF64748B);
}

class FleetTheme {
  static const double cardRadius = 14;
  static const double controlRadius = 12;
  static const double maxContentWidth = 760;
  static const double railBreakpoint = 680;

  static ThemeData light() {
    const canvas = Color(0xFFF6F7F9);
    const surface = Color(0xFFFFFFFF);
    const surfaceMuted = Color(0xFFEEF1F6);
    const border = Color(0xFFE2E6EE);
    const onSurface = Color(0xFF0F172A);
    const onSurfaceVariant = Color(0xFF475569);

    final scheme = ColorScheme.fromSeed(
      seedColor: FleetColors.accentLight,
      brightness: Brightness.light,
      primary: FleetColors.accentLight,
      surface: surface,
      onSurface: onSurface,
      onSurfaceVariant: onSurfaceVariant,
      outlineVariant: border,
      surfaceContainerHighest: surfaceMuted,
    );

    return _buildTheme(
      scheme: scheme,
      scaffoldBg: canvas,
      cardColor: surface,
      borderColor: border,
      inputFill: surfaceMuted,
    );
  }

  static ThemeData dark() {
    const canvas = Color(0xFF0B0E14);
    const surface = Color(0xFF131822);
    const surfaceMuted = Color(0xFF1A2130);
    const border = Color(0xFF252E40);
    const onSurface = Color(0xFFF1F5F9);
    const onSurfaceVariant = Color(0xFF94A3B8);

    final scheme = ColorScheme.fromSeed(
      seedColor: FleetColors.accentDark,
      brightness: Brightness.dark,
      primary: FleetColors.accentDark,
      onPrimary: Colors.white,
      surface: surface,
      onSurface: onSurface,
      onSurfaceVariant: onSurfaceVariant,
      outlineVariant: border,
      surfaceContainerHighest: surfaceMuted,
    );

    return _buildTheme(
      scheme: scheme,
      scaffoldBg: canvas,
      cardColor: surface,
      borderColor: border,
      inputFill: surfaceMuted,
    );
  }

  static ThemeData _buildTheme({
    required ColorScheme scheme,
    required Color scaffoldBg,
    required Color cardColor,
    required Color borderColor,
    required Color inputFill,
  }) {
    final baseText = Typography.material2021(
      platform: TargetPlatform.iOS,
    ).dense.apply(
      bodyColor: scheme.onSurface,
      displayColor: scheme.onSurface,
    );

    final textTheme = baseText.copyWith(
      headlineSmall: baseText.headlineSmall?.copyWith(
        fontSize: 22,
        fontWeight: FontWeight.w700,
        letterSpacing: -0.4,
      ),
      titleLarge: baseText.titleLarge?.copyWith(
        fontSize: 19,
        fontWeight: FontWeight.w700,
        letterSpacing: -0.3,
      ),
      titleMedium: baseText.titleMedium?.copyWith(
        fontSize: 15.5,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.15,
        height: 1.32,
      ),
      titleSmall: baseText.titleSmall?.copyWith(
        fontSize: 13.5,
        fontWeight: FontWeight.w600,
        letterSpacing: -0.1,
      ),
      bodyMedium: baseText.bodyMedium?.copyWith(
        fontSize: 14,
        height: 1.45,
      ),
      bodySmall: baseText.bodySmall?.copyWith(
        fontSize: 12.5,
        height: 1.38,
        fontFeatures: const [FontFeature.tabularFigures()],
      ),
      labelMedium: baseText.labelMedium?.copyWith(
        fontSize: 12,
        fontWeight: FontWeight.w600,
        fontFeatures: const [FontFeature.tabularFigures()],
      ),
    );

    return ThemeData(
      useMaterial3: true,
      colorScheme: scheme,
      scaffoldBackgroundColor: scaffoldBg,
      textTheme: textTheme,
      appBarTheme: AppBarTheme(
        backgroundColor: scaffoldBg,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleTextStyle: textTheme.titleLarge?.copyWith(
          color: scheme.onSurface,
        ),
        iconTheme: IconThemeData(color: scheme.onSurface),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: cardColor,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        indicatorColor: scheme.primary.withValues(alpha: 0.14),
        labelTextStyle: WidgetStateProperty.resolveWith((states) {
          final selected = states.contains(WidgetState.selected);
          return TextStyle(
            fontSize: 12,
            fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
            color: selected ? scheme.primary : scheme.onSurfaceVariant,
          );
        }),
      ),
      navigationRailTheme: NavigationRailThemeData(
        backgroundColor: cardColor,
        indicatorColor: scheme.primary.withValues(alpha: 0.14),
        selectedIconTheme: IconThemeData(color: scheme.primary),
        unselectedIconTheme: IconThemeData(color: scheme.onSurfaceVariant),
      ),
      cardTheme: CardThemeData(
        elevation: 0,
        color: cardColor,
        surfaceTintColor: Colors.transparent,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(cardRadius),
          side: BorderSide(color: borderColor, width: 1),
        ),
        margin: EdgeInsets.zero,
      ),
      dividerTheme: DividerThemeData(
        color: borderColor,
        thickness: 1,
        space: 1,
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(0, 44),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(controlRadius),
          ),
          textStyle: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(0, 44),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          side: BorderSide(color: borderColor),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(controlRadius),
          ),
          textStyle: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          minimumSize: const Size(0, 40),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(controlRadius),
          ),
          textStyle: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: inputFill,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(controlRadius),
          borderSide: BorderSide(color: borderColor),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(controlRadius),
          borderSide: BorderSide(color: borderColor),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(controlRadius),
          borderSide: BorderSide(color: scheme.primary, width: 1.5),
        ),
        contentPadding: const EdgeInsets.symmetric(
          horizontal: 14,
          vertical: 12,
        ),
      ),
      chipTheme: ChipThemeData(
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(999),
        ),
        side: BorderSide(color: borderColor),
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: cardColor,
        surfaceTintColor: Colors.transparent,
        showDragHandle: true,
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      ),
    );
  }
}

/// Constrains content width on large displays (tablets, desktop, landscape)
/// while remaining full-bleed on phones.
class AdaptivePageBody extends StatelessWidget {
  const AdaptivePageBody({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: FleetTheme.maxContentWidth),
        child: child,
      ),
    );
  }
}
