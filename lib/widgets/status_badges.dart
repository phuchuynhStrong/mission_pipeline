import 'package:flutter/material.dart';

Color machineStatusColor(String? status) {
  switch (status) {
    case 'online':
      return const Color(0xFF10B981); // Emerald
    case 'draining':
      return const Color(0xFFF59E0B); // Amber
    case 'offline':
    default:
      return const Color(0xFFEF4444); // Red
  }
}

Color stageStatusColor(String? stage, String? status, {bool waiting = false}) {
  if (waiting || status == 'waiting_user') return const Color(0xFFF59E0B);
  if (stage == 'done' || status == 'done' || status == 'succeeded') {
    return const Color(0xFF10B981);
  }
  if (stage == 'aborted' || status == 'failed' || status == 'error') {
    return const Color(0xFFEF4444);
  }
  return const Color(0xFF6366F1);
}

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

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (showDot) ...[
            Container(
              width: 7,
              height: 7,
              decoration: BoxDecoration(color: color, shape: BoxShape.circle),
            ),
            const SizedBox(width: 5),
          ] else if (icon != null) ...[
            Icon(icon, size: 12, color: color),
            const SizedBox(width: 4),
          ],
          Text(
            label,
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w600,
              color: color,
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
      icon: status == null ? Icons.computer : null,
    );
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
