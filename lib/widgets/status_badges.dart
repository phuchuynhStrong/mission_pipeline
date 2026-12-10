import 'package:flutter/material.dart';

import '../theme/fleet_theme.dart';

Color machineStatusColor(String? status) {
  switch (status) {
    case 'online':
      return FleetColors.emerald;
    case 'draining':
      return FleetColors.amber;
    case 'offline':
    default:
      return FleetColors.crimson;
  }
}

Color stageStatusColor(String? stage, String? status, {bool waiting = false}) {
  if (waiting || status == 'waiting_user') return FleetColors.amber;
  if (stage == 'done' || status == 'done' || status == 'succeeded') {
    return FleetColors.emerald;
  }
  if (stage == 'aborted' || status == 'failed' || status == 'error') {
    return FleetColors.crimson;
  }
  return FleetColors.accentLight;
}

/// High-contrast semantic pill badge that adapts foreground luminance for
/// both light and dark modes (WCAG AA compliant).
class StatusPill extends StatelessWidget {
  const StatusPill({
    super.key,
    required this.label,
    required this.color,
    this.icon,
    this.showDot = false,
  });

  final String label;
  final Color color;
  final IconData? icon;
  final bool showDot;

  Color _foreground(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    if (isDark) {
      return Color.lerp(color, Colors.white, 0.35)!;
    }
    return Color.lerp(color, Colors.black, 0.25)!;
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final fg = _foreground(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3.5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: isDark ? 0.18 : 0.11),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(
          color: color.withValues(alpha: isDark ? 0.34 : 0.28),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (showDot) ...[
            Container(
              width: 6.5,
              height: 6.5,
              decoration: BoxDecoration(color: color, shape: BoxShape.circle),
            ),
            const SizedBox(width: 5),
          ] else if (icon != null) ...[
            Icon(icon, size: 12.5, color: fg),
            const SizedBox(width: 4),
          ],
          Text(
            label,
            style: TextStyle(
              fontSize: 11.5,
              fontWeight: FontWeight.w600,
              color: fg,
              fontFeatures: const [FontFeature.tabularFigures()],
            ),
          ),
        ],
      ),
    );
  }
}

class MachineBadge extends StatelessWidget {
  const MachineBadge({
    super.key,
    required this.name,
    this.status,
  });

  final String name;
  final String? status;

  @override
  Widget build(BuildContext context) {
    final color = status != null
        ? machineStatusColor(status)
        : Theme.of(context).colorScheme.primary;
    return StatusPill(
      label: name,
      color: color,
      showDot: status != null,
      icon: status == null ? Icons.laptop_mac_rounded : null,
    );
  }
}

/// Compact segmented progress bar showing a mission's pipeline stages at a glance.
class StageProgressBar extends StatelessWidget {
  const StageProgressBar({
    super.key,
    required this.stagesOrder,
    required this.stagesSummary,
    this.currentStage,
    this.waiting = false,
  });

  final List<String> stagesOrder;
  final Map<String, dynamic> stagesSummary;
  final String? currentStage;
  final bool waiting;

  @override
  Widget build(BuildContext context) {
    if (stagesOrder.isEmpty) return const SizedBox.shrink();
    final scheme = Theme.of(context).colorScheme;
    final currentIdx = currentStage != null
        ? stagesOrder.indexOf(currentStage!)
        : -1;

    return Semantics(
      label: 'Pipeline stage progress: ${currentStage ?? "unknown"}',
      child: Row(
        children: List.generate(stagesOrder.length, (i) {
          final stage = stagesOrder[i];
          final info = stagesSummary[stage];
          final st = info is Object ? _extractStatus(info) : null;
          final isCurrent = stage == currentStage;
          Color segColor;
          if (st == 'done' || st == 'succeeded' || (currentIdx > i && st == null)) {
            segColor = FleetColors.emerald;
          } else if (st == 'failed' || st == 'error' || stage == 'aborted') {
            segColor = FleetColors.crimson;
          } else if (isCurrent && (waiting || st == 'waiting_user')) {
            segColor = FleetColors.amber;
          } else if (isCurrent) {
            segColor = scheme.primary;
          } else {
            segColor = scheme.outlineVariant.withValues(alpha: 0.7);
          }

          return Expanded(
            child: Container(
              height: 4.5,
              margin: EdgeInsets.only(right: i == stagesOrder.length - 1 ? 0 : 4),
              decoration: BoxDecoration(
                color: segColor,
                borderRadius: BorderRadius.circular(999),
              ),
            ),
          );
        }),
      ),
    );
  }

  static String? _extractStatus(dynamic info) {
    try {
      return info.status as String?;
    } catch (_) {
      return null;
    }
  }
}

String formatRelativeAge(int? ageSec) {
  if (ageSec == null) return 'never';
  if (ageSec < 5) return 'just now';
  if (ageSec < 60) return '${ageSec}s ago';
  final min = ageSec ~/ 60;
  if (min < 60) return '${min}m ago';
  final hr = min ~/ 60;
  if (hr < 24) return '${hr}h ago';
  return '${hr ~/ 24}d ago';
}

String? formatIsoAge(String? iso, {DateTime? now}) {
  if (iso == null || iso.isEmpty) return null;
  final parsed = DateTime.tryParse(iso);
  if (parsed == null) return null;
  final diff = (now ?? DateTime.now()).difference(parsed).inSeconds;
  if (diff < 0) return 'just now';
  return formatRelativeAge(diff);
}
