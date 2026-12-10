import 'package:flutter/material.dart';

import '../theme/fleet_theme.dart';
import 'linear_primitives.dart';

Color machineStatusColor(String? status, [FleetPalette? palette]) {
  final p = palette ?? FleetPalette.dark;
  switch (status) {
    case 'online':
      return p.signalGreen;
    case 'draining':
      return p.signalAmber;
    case 'offline':
    default:
      return p.signalRed;
  }
}

Color stageStatusColor(
  String? stage,
  String? status, {
  bool waiting = false,
  FleetPalette? palette,
}) {
  final p = palette ?? FleetPalette.dark;
  if (waiting || status == 'waiting_user') return p.signalAmber;
  if (stage == 'done' || status == 'done' || status == 'succeeded') {
    return p.signalGreen;
  }
  if (stage == 'aborted' || status == 'failed' || status == 'error') {
    return p.signalRed;
  }
  return p.signalViolet;
}

/// Whisper-thin 3px segmented stage progress indicator.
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
    final p = FleetPalette.of(context);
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
          if (st == 'done' ||
              st == 'succeeded' ||
              (currentIdx > i && st == null)) {
            segColor = p.signalGreen;
          } else if (st == 'failed' || st == 'error' || stage == 'aborted') {
            segColor = p.signalRed;
          } else if (isCurrent && (waiting || st == 'waiting_user')) {
            segColor = p.signalAmber;
          } else if (isCurrent) {
            segColor = p.textPrimary;
          } else {
            segColor = p.border;
          }

          return Expanded(
            child: Container(
              height: 3,
              margin: EdgeInsets.only(right: i == stagesOrder.length - 1 ? 0 : 3),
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

/// Minimal inline metadata strip with a 7px dot (zero boxed pill clutter).
class InlineStatusLabel extends StatelessWidget {
  const InlineStatusLabel({
    super.key,
    required this.label,
    required this.color,
    this.glow = false,
  });

  final String label;
  final Color color;
  final bool glow;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        StatusDot(color: color, size: 6.5, glow: glow),
        const SizedBox(width: 6),
        Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w500,
            color: p.textSecondary,
          ),
        ),
      ],
    );
  }
}

String formatRelativeAge(int? ageSec) {
  if (ageSec == null) return 'never';
  if (ageSec < 5) return 'now';
  if (ageSec < 60) return '${ageSec}s';
  final min = ageSec ~/ 60;
  if (min < 60) return '${min}m';
  final hr = min ~/ 60;
  if (hr < 24) return '${hr}h';
  return '${hr ~/ 24}d';
}

String? formatIsoAge(String? iso, {DateTime? now}) {
  if (iso == null || iso.isEmpty) return null;
  final parsed = DateTime.tryParse(iso);
  if (parsed == null) return null;
  final diff = (now ?? DateTime.now()).difference(parsed).inSeconds;
  if (diff < 0) return 'now';
  return formatRelativeAge(diff);
}
