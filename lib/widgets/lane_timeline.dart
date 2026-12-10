import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../models/fleet_models.dart';
import '../theme/fleet_theme.dart';

/// Renders the Hub's pre-computed mission lane timeline (`timeline`) with a
/// role color legend and crisp CustomPainter bars, bands, and tabular time ticks.
class LaneTimelineWidget extends StatelessWidget {
  const LaneTimelineWidget({
    super.key,
    required this.timeline,
  });

  final TimelineLayout timeline;

  @override
  Widget build(BuildContext context) {
    if (timeline.isEmpty) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Row(
          children: [
            Icon(
              Icons.timeline_rounded,
              size: 18,
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                'No agent lane activity recorded yet. Bars appear as stages dispatch workers.',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
            ),
          ],
        ),
      );
    }

    const double tickAxisWidth = 52;
    const double slotWidth = 44;
    const double colPadding = 14;
    const double headerHeight = 30;
    final double totalSlotsWidth = timeline.columns.fold<double>(
      0,
      (sum, c) => sum + math.max(66, c.slots * slotWidth + colPadding),
    );
    final double canvasWidth = math.max(320, tickAxisWidth + totalSlotsWidth + 16);
    final double canvasHeight = math.max(128, timeline.height + headerHeight + 14);

    final isDark = Theme.of(context).brightness == Brightness.dark;
    final scheme = Theme.of(context).colorScheme;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Compact role legend
        Wrap(
          spacing: 12,
          runSpacing: 6,
          children: timeline.columns.map((col) {
            final c = LaneTimelinePainter.roleColor(col.role);
            return Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 8,
                  height: 8,
                  decoration: BoxDecoration(
                    color: c,
                    borderRadius: BorderRadius.circular(2.5),
                  ),
                ),
                const SizedBox(width: 5),
                Text(
                  col.role,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: scheme.onSurfaceVariant,
                    fontWeight: FontWeight.w500,
                  ),
                ),
              ],
            );
          }).toList(),
        ),
        const SizedBox(height: 10),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: SizedBox(
            width: canvasWidth,
            height: canvasHeight,
            child: CustomPaint(
              painter: LaneTimelinePainter(
                timeline: timeline,
                isDark: isDark,
                textColor: scheme.onSurface,
                mutedColor: scheme.onSurfaceVariant,
                gridColor: scheme.outlineVariant.withValues(alpha: 0.6),
              ),
            ),
          ),
        ),
      ],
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
  static const double _slotWidth = 44;
  static const double _colPadding = 14;
  static const double _headerHeight = 30;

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
        return FleetColors.amber;
      case 'verify':
      case 'autogate':
        return FleetColors.emerald;
      default:
        return FleetColors.slateMuted;
    }
  }

  @override
  void paint(Canvas canvas, Size size) {
    final gridPaint = Paint()
      ..color = gridColor
      ..strokeWidth = 1;

    // 1. Compute column X offsets & headers.
    final colRects = <String, ({double x, double width, int slots})>{};
    double cursorX = _tickAxisWidth;
    for (final col in timeline.columns) {
      final w = math.max(66.0, col.slots * _slotWidth + _colPadding);
      colRects[col.role] = (x: cursorX, width: w, slots: col.slots);

      final tp = TextPainter(
        text: TextSpan(
          text: col.role,
          style: TextStyle(
            color: textColor,
            fontSize: 11.5,
            fontWeight: FontWeight.w600,
          ),
        ),
        textDirection: TextDirection.ltr,
        maxLines: 1,
      )..layout(maxWidth: w - 6);
      tp.paint(
        canvas,
        Offset(cursorX + (w - tp.width) / 2, (_headerHeight - tp.height) / 2),
      );

      canvas.drawLine(
        Offset(cursorX, _headerHeight),
        Offset(cursorX, size.height),
        gridPaint,
      );
      cursorX += w;
    }

    canvas.drawLine(
      Offset(0, _headerHeight),
      Offset(size.width, _headerHeight),
      gridPaint,
    );

    // 2. Paint wait / idle / skip bands
    for (final band in timeline.bands) {
      final top = _headerHeight + band.y1;
      final bottom = _headerHeight + band.y2;
      final bandColor = switch (band.kind) {
        'wait' => FleetColors.amber.withValues(alpha: isDark ? 0.16 : 0.12),
        'skip' => FleetColors.accentDark.withValues(alpha: isDark ? 0.14 : 0.08),
        _ => mutedColor.withValues(alpha: isDark ? 0.10 : 0.07),
      };
      canvas.drawRect(
        Rect.fromLTRB(_tickAxisWidth, top, size.width, bottom),
        Paint()..color = bandColor,
      );
      final tp = TextPainter(
        text: TextSpan(
          text: band.label,
          style: TextStyle(
            color: band.kind == 'wait'
                ? (isDark ? FleetColors.amberLightText : FleetColors.amberDarkText)
                : mutedColor,
            fontSize: 10.5,
            fontWeight: FontWeight.w500,
          ),
        ),
        textDirection: TextDirection.ltr,
        maxLines: 1,
      )..layout(maxWidth: size.width - _tickAxisWidth - 14);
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
            fontSize: 10.5,
            fontFeatures: const [FontFeature.tabularFigures()],
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(_tickAxisWidth - tp.width - 8, y - tp.height / 2));
    }

    // 4. Paint lane bars with duration labels on tall bars
    for (final bar in timeline.bars) {
      final col = colRects[bar.role];
      if (col == null) continue;
      final slotSpan = (col.width - _colPadding) / math.max(1, col.slots);
      final barWidth = math.max(20.0, slotSpan - 8);
      final left =
          col.x + _colPadding / 2 + bar.slot * slotSpan + (slotSpan - barWidth) / 2;
      final top = _headerHeight + bar.y1;
      final bottom = _headerHeight + math.max(bar.y2, bar.y1 + 10);
      final height = bottom - top;
      final rrect = RRect.fromRectAndRadius(
        Rect.fromLTRB(left, top, left + barWidth, bottom),
        const Radius.circular(6),
      );

      final isFailed = bar.outcome == 'failed' || bar.outcome == 'error';
      final baseColor = isFailed ? FleetColors.crimson : roleColor(bar.role);

      canvas.drawRRect(
        rrect,
        Paint()..color = baseColor.withValues(alpha: bar.open ? 0.78 : 0.92),
      );
      if (bar.open) {
        canvas.drawRRect(
          rrect,
          Paint()
            ..color = isDark ? Colors.white : baseColor
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.6,
        );
      }

      if (height >= 26 && bar.duration.isNotEmpty) {
        final tp = TextPainter(
          text: TextSpan(
            text: bar.duration,
            style: const TextStyle(
              color: Colors.white,
              fontSize: 9.5,
              fontWeight: FontWeight.w700,
              fontFeatures: [FontFeature.tabularFigures()],
            ),
          ),
          textDirection: TextDirection.ltr,
          maxLines: 1,
        )..layout(maxWidth: barWidth - 4);
        if (tp.width <= barWidth - 2) {
          tp.paint(
            canvas,
            Offset(left + (barWidth - tp.width) / 2, top + (height - tp.height) / 2),
          );
        }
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
