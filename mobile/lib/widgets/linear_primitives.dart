import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../theme/fleet_theme.dart';

/// Bespoke Linear / Raycast UI primitives — zero Material 3 template chrome.

enum LinearButtonVariant { primary, secondary, ghost, destructive }

class LinearButton extends StatelessWidget {
  const LinearButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.icon,
    this.variant = LinearButtonVariant.primary,
    this.compact = false,
    this.loading = false,
    this.expand = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final IconData? icon;
  final LinearButtonVariant variant;
  final bool compact;
  final bool loading;
  final bool expand;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final disabled = onPressed == null || loading;

    final Color bg;
    final Color fg;
    final Color? border;
    switch (variant) {
      case LinearButtonVariant.primary:
        bg = disabled ? p.surfaceRecessed : p.primaryBg;
        fg = disabled ? p.textTertiary : p.primaryFg;
        border = null;
      case LinearButtonVariant.secondary:
        bg = p.surfaceRaised;
        fg = disabled ? p.textTertiary : p.textPrimary;
        border = p.border;
      case LinearButtonVariant.ghost:
        bg = Colors.transparent;
        fg = disabled ? p.textTertiary : p.textSecondary;
        border = null;
      case LinearButtonVariant.destructive:
        bg = p.signalRed.withValues(alpha: 0.10);
        fg = disabled ? p.textTertiary : p.signalRed;
        border = p.signalRed.withValues(alpha: 0.25);
    }

    final child = Material(
      color: bg,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
        side: border != null ? BorderSide(color: border) : BorderSide.none,
      ),
      child: InkWell(
        onTap: disabled ? null : onPressed,
        borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
        child: Padding(
          padding: EdgeInsets.symmetric(
            horizontal: compact ? 10 : 14,
            vertical: compact ? 7 : 10,
          ),
          child: Row(
            mainAxisSize: expand ? MainAxisSize.max : MainAxisSize.min,
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              if (loading) ...[
                SizedBox(
                  width: 14,
                  height: 14,
                  child: CircularProgressIndicator(
                    strokeWidth: 1.8,
                    color: fg,
                  ),
                ),
                const SizedBox(width: 8),
              ] else if (icon != null) ...[
                Icon(icon, size: compact ? 14 : 16, color: fg),
                const SizedBox(width: 6),
              ],
              Text(
                label,
                style: TextStyle(
                  fontSize: compact ? 12.5 : 13.5,
                  fontWeight: FontWeight.w500,
                  color: fg,
                  letterSpacing: -0.1,
                ),
              ),
            ],
          ),
        ),
      ),
    );

    return expand ? SizedBox(width: double.infinity, child: child) : child;
  }
}

/// Clean recessed sliding segmented control (zero Material checkmarks).
class LinearSegmentedControl<T> extends StatelessWidget {
  const LinearSegmentedControl({
    super.key,
    required this.value,
    required this.options,
    required this.onChanged,
  });

  final T value;
  final List<({T value, String label})> options;
  final ValueChanged<T>? onChanged;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: p.surfaceRecessed,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(color: p.borderSubtle),
      ),
      child: Row(
        children: options.map((opt) {
          final selected = opt.value == value;
          return Expanded(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: onChanged == null
                  ? null
                  : () {
                      if (!selected) {
                        HapticFeedback.selectionClick();
                        onChanged!(opt.value);
                      }
                    },
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 160),
                curve: Curves.easeOutCubic,
                padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 10),
                decoration: BoxDecoration(
                  color: selected ? p.surfaceRaised : Colors.transparent,
                  borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
                  border: selected ? Border.all(color: p.border) : null,
                ),
                child: Text(
                  opt.label,
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontSize: 13,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                    color: selected ? p.textPrimary : p.textSecondary,
                    letterSpacing: -0.1,
                  ),
                ),
              ),
            ),
          );
        }).toList(),
      ),
    );
  }
}

/// Label-above-input field with crisp hairline border and optional suffix.
class LinearLabeledField extends StatelessWidget {
  const LinearLabeledField({
    super.key,
    required this.label,
    required this.child,
  });

  final String label;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: TextStyle(
            fontSize: 12.5,
            fontWeight: FontWeight.w500,
            color: p.textSecondary,
          ),
        ),
        const SizedBox(height: 6),
        child,
      ],
    );
  }
}

/// Single hairline-divided surface group (replaces nested/stacked Material cards).
class LinearGroup extends StatelessWidget {
  const LinearGroup({
    super.key,
    required this.children,
  });

  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    if (children.isEmpty) return const SizedBox.shrink();
    return Container(
      decoration: BoxDecoration(
        color: p.surface,
        borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
        border: Border.all(color: p.border),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (var i = 0; i < children.length; i++) ...[
            if (i > 0) Divider(height: 1, thickness: 1, color: p.borderSubtle),
            children[i],
          ],
        ],
      ),
    );
  }
}

/// Quiet Linear-style section label with optional trailing count/action.
class LinearSectionHeader extends StatelessWidget {
  const LinearSectionHeader({
    super.key,
    required this.title,
    this.count,
    this.trailing,
  });

  final String title;
  final int? count;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(
        children: [
          Text(
            title,
            style: TextStyle(
              fontSize: 12.5,
              fontWeight: FontWeight.w500,
              color: p.textSecondary,
              letterSpacing: 0.1,
            ),
          ),
          if (count != null) ...[
            const SizedBox(width: 6),
            Text(
              '$count',
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w500,
                color: p.textTertiary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
          const Spacer(),
          ?trailing,
        ],
      ),
    );
  }
}

/// Tiny 7px luminous status dot — replaces noisy pill badges.
class StatusDot extends StatelessWidget {
  const StatusDot({
    super.key,
    required this.color,
    this.size = 7,
    this.glow = false,
  });

  final Color color;
  final double size;
  final bool glow;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: color,
        shape: BoxShape.circle,
        boxShadow: glow
            ? [
                BoxShadow(
                  color: color.withValues(alpha: 0.45),
                  blurRadius: 6,
                  spreadRadius: 1,
                ),
              ]
            : null,
      ),
    );
  }
}
