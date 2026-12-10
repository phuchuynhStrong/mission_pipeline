import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../models/fleet_models.dart';

/// Renders the Hub's pre-computed mission lane timeline (`timeline`) using a CustomPainter.
class LaneTimelineWidget extends StatelessWidget {
  const LaneTimelineWidget({
    super.key,
    required this.timeline,
  });

  final TimelineLayout timeline;

  @override
  Widget build(BuildContext context) {
    if (timeline.isEmpty) {
      return Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.surfaceContainerHighest.withValues(alpha: 0.35),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Text(
          'No agent lane activity recorded yet.',
          style: Theme.of(context).textTheme.bodyMedium?.copyWith(
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
        ),
      );
    }

    const double tickAxisWidth = 52;
    const double slotWidth = 28;
    const double colPadding = 12;
    const double headerHeight = 28;
    final double totalSlotsWidth = timeline.columns.fold<double>(
      0,
      (sum, c) => sum + math.max(54, c.slots * slotWidth + colPadding),
    );
    final double canvasWidth = math.max(320, tickAxisWidth + totalSlotsWidth + 16);
    final double canvasHeight = math.max(120, timeline.height + headerHeight + 12);

    final isDark = Theme.of(context).brightness == Brightness.dark;

    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: SizedBox(
        width: canvasWidth,
        height: canvasHeight,
        child: CustomPaint(
          painter: LaneTimelinePainter(
            timeline: timeline,
            isDark: isDark,
            textColor: Theme.of(context).colorScheme.onSurface,
            mutedColor: Theme.of(context).colorScheme.onSurfaceVariant,
            gridColor: Theme.of(context).colorScheme.outlineVariant.withValues(alpha: 0.45),
          ),
        ),
      ),
    );
  }
}

class LaneTimelinePainter extends CustomPainter {
  LaneTimelinePainter({
    required this.timeline,
    required this.isDark,
    required this.textColor,
    required this.mutedColor,
    required this.gridColor,
  });

  final TimelineLayout timeline;
  final bool isDark;
  final Color textColor;
  final Color mutedColor;
  final Color gridColor;

  static const double _tickAxisWidth = 52;
  static const double _slotWidth = 28;
  static const double _colPadding = 12;
  static const double _headerHeight = 28;

  static Color roleColor(String role) {
    switch (role) {
      case 'reader':
        return const Color(0xFF06B6D4);
      case 'validator':
        return const Color(0xFF8B5CF6);
      case 'senior':
      case 'planner':
        return const Color(0xFF6366F1);
      case 'build':
        return const Color(0xFF3B82F6);
      case 'review':
      case 'greptile':
        return const Color(0xFFF59E0B);
      case 'verify':
      case 'autogate':
        return const Color(0xFF10B981);
      default:
        return const Color(0xFF64748B);
    }
  }

  @override
  void paint(Canvas canvas, Size size) {
    final gridPaint = Paint()
      ..color = gridColor
      ..strokeWidth = 1;

    // 1. Compute column X offsets.
    final colRects = <String, ({double x, double width, int slots})>{};
    double cursorX = _tickAxisWidth;
    for (final col in timeline.columns) {
      final w = math.max(54.0, col.slots * _slotWidth + _colPadding);
      colRects[col.role] = (x: cursorX, width: w, slots: col.slots);

      // Header text
      final tp = TextPainter(
        text: TextSpan(
          text: col.role,
          style: TextStyle(
            color: textColor,
            fontSize: 11,
            fontWeight: FontWeight.w600,
          ),
        ),
        textDirection: TextDirection.ltr,
        maxLines: 1,
      )..layout(maxWidth: w - 4);
      tp.paint(
        canvas,
        Offset(cursorX + (w - tp.width) / 2, (_headerHeight - tp.height) / 2),
      );

      // Vertical column divider
      canvas.drawLine(
        Offset(cursorX, _headerHeight),
        Offset(cursorX, size.height),
        gridPaint,
      );
      cursorX += w;
    }

    // Header bottom divider
    canvas.drawLine(
      Offset(0, _headerHeight),
      Offset(size.width, _headerHeight),
      gridPaint,
    );

    // 2. Paint bands (wait / idle / skip)
    for (final band in timeline.bands) {
      final top = _headerHeight + band.y1;
      final bottom = _headerHeight + band.y2;
      final bandColor = switch (band.kind) {
        'wait' => const Color(0xFFF59E0B).withValues(alpha: isDark ? 0.16 : 0.12),
        'skip' => const Color(0xFF6366F1).withValues(alpha: isDark ? 0.14 : 0.09),
        _ => mutedColor.withValues(alpha: isDark ? 0.10 : 0.08),
      };
      canvas.drawRect(
        Rect.fromLTRB(_tickAxisWidth, top, size.width, bottom),
        Paint()..color = bandColor,
      );
      final tp = TextPainter(
        text: TextSpan(
          text: band.label,
          style: TextStyle(
            color: mutedColor,
            fontSize: 10,
            fontStyle: FontStyle.italic,
          ),
        ),
        textDirection: TextDirection.ltr,
        maxLines: 1,
      )..layout(maxWidth: size.width - _tickAxisWidth - 12);
      tp.paint(
        canvas,
        Offset(_tickAxisWidth + 8, top + ((bottom - top) - tp.height) / 2),
      );
    }

    // 3. Paint time ticks on left axis
    for (final tick in timeline.ticks) {
      final y = _headerHeight + tick.y;
      canvas.drawLine(
        Offset(_tickAxisWidth - 4, y),
        Offset(size.width, y),
        Paint()
          ..color = gridColor.withValues(alpha: 0.45)
          ..strokeWidth = 0.75,
      );
      final tp = TextPainter(
        text: TextSpan(
          text: tick.label,
          style: TextStyle(
            color: mutedColor,
            fontSize: 10,
            fontFeatures: const [FontFeature.tabularFigures()],
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(_tickAxisWidth - tp.width - 8, y - tp.height / 2));
    }

    // 4. Paint lane bars
    for (final bar in timeline.bars) {
      final col = colRects[bar.role];
      if (col == null) continue;
      final slotSpan = (col.width - _colPadding) / math.max(1, col.slots);
      final barWidth = math.max(14.0, slotSpan - 6);
      final left = col.x + _colPadding / 2 + bar.slot * slotSpan + (slotSpan - barWidth) / 2;
      final top = _headerHeight + bar.y1;
      final bottom = _headerHeight + math.max(bar.y2, bar.y1 + 8);
      final rrect = RRect.fromRectAndRadius(
        Rect.fromLTRB(left, top, left + barWidth, bottom),
        const Radius.circular(5),
      );

      final isFailed = bar.outcome == 'failed' || bar.outcome == 'error';
      final baseColor = isFailed ? const Color(0xFFEF4444) : roleColor(bar.role);

      canvas.drawRRect(
        rrect,
        Paint()..color = baseColor.withValues(alpha: bar.open ? 0.65 : 0.9),
      );
      if (bar.open) {
        canvas.drawRRect(
          rrect,
          Paint()
            ..color = baseColor
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.8,
        );
      }
    }
  }

  @override
  bool shouldRepaint(covariant LaneTimelinePainter oldDelegate) {
    return oldDelegate.timeline != timeline ||
        oldDelegate.isDark != isDark ||
        oldDelegate.textColor != textColor;
  }
}
