import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'missions_screen.dart';

Color linearStateColor(FleetPalette p, String? stateType) {
  switch ((stateType ?? '').toLowerCase()) {
    case 'completed':
      return p.signalGreen;
    case 'started':
      return p.signalAmber;
    case 'canceled':
    case 'cancelled':
      return p.signalRed;
    default:
      return p.textTertiary;
  }
}

/// Full Linear issue reader with metadata, description, sub-issues,
/// relations, attachments, comments, and one-tap Launch Mission.
class LinearIssueScreen extends StatefulWidget {
  const LinearIssueScreen({
    super.key,
    required this.store,
    required this.issueId,
    this.initialSummary,
  });

  final FleetStore store;
  final String issueId;
  final LinearIssueSummary? initialSummary;

  @override
  State<LinearIssueScreen> createState() => _LinearIssueScreenState();
}

class _LinearIssueScreenState extends State<LinearIssueScreen> {
  LinearIssueDetail? _detail;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool refresh = false}) async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final detail = await widget.store.fetchLinearIssue(
        widget.issueId,
        refresh: refresh,
      );
      if (mounted) {
        setState(() {
          _detail = detail;
          _loading = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e.toString();
          _loading = false;
        });
      }
    }
  }

  void _launchFromIssue(LinearIssueSummary issue) {
    showLaunchMissionSheet(
      context,
      widget.store,
      initialTicket: issue.displayKey,
    );
  }

  void _openSubIssue(LinearIssueSummary child) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => LinearIssueScreen(
          store: widget.store,
          issueId: child.displayKey,
          initialSummary: child,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final issue = _detail?.issue ?? widget.initialSummary;
    final titleKey = issue?.displayKey ?? widget.issueId;

    return Scaffold(
      appBar: AppBar(
        title: Text(
          titleKey,
          style: TextStyle(
            fontFamily: FleetTheme.monoFont,
            fontSize: 15,
            fontWeight: FontWeight.w600,
            color: p.textPrimary,
          ),
        ),
        actions: [
          if (issue != null)
            LinearButton(
              key: const Key('linear_issue_launch_btn'),
              label: 'Launch',
              icon: Icons.bolt_rounded,
              compact: true,
              onPressed: () => _launchFromIssue(issue),
            ),
          IconButton(
            tooltip: 'Refresh',
            onPressed: _loading ? null : () => _load(refresh: true),
            icon: const Icon(Icons.refresh_rounded, size: 19),
          ),
          const SizedBox(width: 6),
        ],
      ),
      body: AdaptivePageBody(
        child: _loading && _detail == null && issue == null
            ? const Center(child: CircularProgressIndicator())
            : RefreshIndicator(
                onRefresh: () => _load(refresh: true),
                child: ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.fromLTRB(20, 12, 20, 40),
                  children: [
                    if (_error != null) ...[
                      Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: p.signalRed.withValues(alpha: 0.10),
                          borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                          border: Border.all(
                            color: p.signalRed.withValues(alpha: 0.28),
                          ),
                        ),
                        child: Row(
                          children: [
                            StatusDot(color: p.signalRed, size: 7),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Text(
                                _error!,
                                style: TextStyle(
                                  fontSize: 12.5,
                                  color: p.signalRed,
                                ),
                              ),
                            ),
                            LinearButton(
                              label: 'Retry',
                              variant: LinearButtonVariant.ghost,
                              compact: true,
                              onPressed: () => _load(refresh: true),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 16),
                    ],
                    if (issue != null) ...[
                      // Headline
                      Text(
                        issue.title,
                        style: Theme.of(context).textTheme.titleLarge?.copyWith(
                          height: 1.3,
                        ),
                      ),
                      const SizedBox(height: 14),

                      // Metadata properties group
                      LinearGroup(
                        children: [
                          _MetaRow(
                            label: 'Status',
                            valueWidget: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                StatusDot(
                                  color: linearStateColor(p, issue.stateType),
                                  size: 7,
                                ),
                                const SizedBox(width: 7),
                                Text(
                                  issue.stateName ?? 'Unknown',
                                  style: TextStyle(
                                    fontSize: 13,
                                    color: p.textPrimary,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          if (issue.priorityLabel != null)
                            _MetaRow(
                              label: 'Priority',
                              value: issue.priorityLabel!,
                            ),
                          if (issue.assigneeName != null)
                            _MetaRow(
                              label: 'Assignee',
                              value: issue.assigneeName!,
                            ),
                          if (issue.teamName != null || issue.teamKey != null)
                            _MetaRow(
                              label: 'Team',
                              value: issue.teamName ?? issue.teamKey!,
                            ),
                          if (issue.labels.isNotEmpty)
                            _MetaRow(
                              label: 'Labels',
                              value: issue.labels.join(', '),
                            ),
                          if (issue.updatedAt != null)
                            _MetaRow(
                              label: 'Updated',
                              value: formatIsoAge(issue.updatedAt) ??
                                  issue.updatedAt!,
                            ),
                        ],
                      ),

                      if (issue.url != null && issue.url!.isNotEmpty) ...[
                        const SizedBox(height: 10),
                        Align(
                          alignment: Alignment.centerLeft,
                          child: LinearButton(
                            label: 'Copy Linear URL',
                            icon: Icons.link_rounded,
                            variant: LinearButtonVariant.secondary,
                            compact: true,
                            onPressed: () {
                              Clipboard.setData(ClipboardData(text: issue.url!));
                              ScaffoldMessenger.of(context).showSnackBar(
                                const SnackBar(
                                  content: Text('Copied Linear URL'),
                                ),
                              );
                            },
                          ),
                        ),
                      ],

                      // Description
                      const SizedBox(height: 22),
                      const LinearSectionHeader(title: 'Description'),
                      Container(
                        padding: const EdgeInsets.all(14),
                        decoration: BoxDecoration(
                          color: p.surface,
                          borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                          border: Border.all(color: p.border),
                        ),
                        child: SelectableText(
                          (issue.description != null &&
                                  issue.description!.trim().isNotEmpty)
                              ? issue.description!.trim()
                              : 'No description provided.',
                          style: TextStyle(
                            fontSize: 13.5,
                            height: 1.5,
                            color: (issue.description != null &&
                                    issue.description!.trim().isNotEmpty)
                                ? p.textPrimary
                                : p.textTertiary,
                          ),
                        ),
                      ),
                    ],

                    if (_loading && _detail == null) ...[
                      const SizedBox(height: 20),
                      const Center(
                        child: SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                      ),
                    ],

                    if (_detail != null) ...[
                      // Sub-issues
                      if (_detail!.children.isNotEmpty) ...[
                        const SizedBox(height: 22),
                        LinearSectionHeader(
                          title: 'Sub-issues',
                          count: _detail!.children.length,
                        ),
                        LinearGroup(
                          children: _detail!.children.map((child) {
                            return InkWell(
                              onTap: () => _openSubIssue(child),
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 14,
                                  vertical: 11,
                                ),
                                child: Row(
                                  children: [
                                    StatusDot(
                                      color: linearStateColor(p, child.stateType),
                                      size: 7,
                                    ),
                                    const SizedBox(width: 10),
                                    Text(
                                      child.displayKey,
                                      style: TextStyle(
                                        fontFamily: FleetTheme.monoFont,
                                        fontSize: 12,
                                        color: p.textSecondary,
                                      ),
                                    ),
                                    const SizedBox(width: 10),
                                    Expanded(
                                      child: Text(
                                        child.title,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        style: TextStyle(
                                          fontSize: 13.5,
                                          color: p.textPrimary,
                                        ),
                                      ),
                                    ),
                                    Icon(
                                      Icons.chevron_right_rounded,
                                      size: 16,
                                      color: p.textTertiary,
                                    ),
                                  ],
                                ),
                              ),
                            );
                          }).toList(),
                        ),
                      ],

                      // Relations
                      if (_detail!.relations.isNotEmpty) ...[
                        const SizedBox(height: 22),
                        LinearSectionHeader(
                          title: 'Relations',
                          count: _detail!.relations.length,
                        ),
                        LinearGroup(
                          children: _detail!.relations.map((rel) {
                            return Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 14,
                                vertical: 10,
                              ),
                              child: Row(
                                children: [
                                  Text(
                                    rel.type,
                                    style: TextStyle(
                                      fontSize: 11.5,
                                      fontWeight: FontWeight.w500,
                                      color: p.textTertiary,
                                    ),
                                  ),
                                  const SizedBox(width: 10),
                                  Text(
                                    rel.relatedIdentifier,
                                    style: TextStyle(
                                      fontFamily: FleetTheme.monoFont,
                                      fontSize: 12,
                                      color: p.textSecondary,
                                    ),
                                  ),
                                  const SizedBox(width: 8),
                                  Expanded(
                                    child: Text(
                                      rel.relatedTitle ?? '',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(
                                        fontSize: 13,
                                        color: p.textPrimary,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            );
                          }).toList(),
                        ),
                      ],

                      // Attachments
                      if (_detail!.attachments.isNotEmpty) ...[
                        const SizedBox(height: 22),
                        LinearSectionHeader(
                          title: 'Attachments',
                          count: _detail!.attachments.length,
                        ),
                        LinearGroup(
                          children: _detail!.attachments.map((att) {
                            return Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 14,
                                vertical: 10,
                              ),
                              child: Row(
                                children: [
                                  Icon(
                                    Icons.attach_file_rounded,
                                    size: 15,
                                    color: p.textTertiary,
                                  ),
                                  const SizedBox(width: 8),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          att.title,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: TextStyle(
                                            fontSize: 13,
                                            fontWeight: FontWeight.w500,
                                            color: p.textPrimary,
                                          ),
                                        ),
                                        if (att.subtitle != null)
                                          Text(
                                            att.subtitle!,
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: TextStyle(
                                              fontSize: 12,
                                              color: p.textTertiary,
                                            ),
                                          ),
                                      ],
                                    ),
                                  ),
                                ],
                              ),
                            );
                          }).toList(),
                        ),
                      ],

                      // Comments
                      const SizedBox(height: 22),
                      LinearSectionHeader(
                        title: 'Comments',
                        count: _detail!.comments.length,
                      ),
                      if (_detail!.comments.isEmpty)
                        Text(
                          'No comments yet.',
                          style: TextStyle(fontSize: 13, color: p.textTertiary),
                        )
                      else
                        LinearGroup(
                          children: _detail!.comments.map((c) {
                            final age = formatIsoAge(c.createdAt);
                            return Padding(
                              padding: const EdgeInsets.all(14),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Text(
                                        c.authorName ?? 'Member',
                                        style: TextStyle(
                                          fontSize: 12.5,
                                          fontWeight: FontWeight.w600,
                                          color: p.textPrimary,
                                        ),
                                      ),
                                      if (age != null) ...[
                                        const SizedBox(width: 8),
                                        Text(
                                          age,
                                          style: TextStyle(
                                            fontSize: 12,
                                            color: p.textTertiary,
                                          ),
                                        ),
                                      ],
                                    ],
                                  ),
                                  const SizedBox(height: 6),
                                  SelectableText(
                                    c.body,
                                    style: TextStyle(
                                      fontSize: 13.5,
                                      height: 1.45,
                                      color: p.textSecondary,
                                    ),
                                  ),
                                ],
                              ),
                            );
                          }).toList(),
                        ),
                    ],
                  ],
                ),
              ),
      ),
    );
  }
}

class _MetaRow extends StatelessWidget {
  const _MetaRow({
    required this.label,
    this.value,
    this.valueWidget,
  });

  final String label;
  final String? value;
  final Widget? valueWidget;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      child: Row(
        children: [
          SizedBox(
            width: 86,
            child: Text(
              label,
              style: TextStyle(fontSize: 12.5, color: p.textTertiary),
            ),
          ),
          Expanded(
            child: valueWidget ??
                Text(
                  value ?? '',
                  style: TextStyle(fontSize: 13, color: p.textPrimary),
                ),
          ),
        ],
      ),
    );
  }
}
