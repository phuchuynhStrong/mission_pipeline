import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/fleet_models.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import '../widgets/status_badges.dart';
import 'linear_issue_screen.dart';
import 'missions_screen.dart';

/// Linear tickets browser backed by `/api/linear/list` and `/api/linear/search`
/// (relayed through an online Mac Bridge in Hub mode).
class LinearScreen extends StatefulWidget {
  const LinearScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<LinearScreen> createState() => _LinearScreenState();
}

class _LinearScreenState extends State<LinearScreen> {
  static const _filters = [
    (value: 'assigned', label: 'Assigned'),
    (value: 'open', label: 'Open'),
    (value: 'created', label: 'Created'),
    (value: 'all', label: 'All'),
    (value: 'completed', label: 'Done'),
  ];

  final _searchController = TextEditingController();
  String _filter = 'assigned';
  String _activeSearch = '';
  List<LinearIssueSummary> _issues = const [];
  bool _loading = false;
  bool _loadedOnce = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _load({bool refresh = false}) async {
    if (!widget.store.isConnected) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = _activeSearch.isNotEmpty
          ? await widget.store.searchLinearIssues(_activeSearch)
          : await widget.store.fetchLinearList(
              filter: _filter,
              refresh: refresh,
            );
      if (mounted) {
        setState(() {
          _issues = res.issues;
          _loading = false;
          _loadedOnce = true;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e.toString();
          _loading = false;
          _loadedOnce = true;
        });
      }
    }
  }

  void _submitSearch(String raw) {
    final trimmed = raw.trim();
    if (trimmed == _activeSearch && _loadedOnce) return;
    setState(() => _activeSearch = trimmed);
    _load();
  }

  void _clearSearch() {
    _searchController.clear();
    if (_activeSearch.isEmpty) return;
    setState(() => _activeSearch = '');
    _load();
  }

  void _openIssue(LinearIssueSummary issue) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => LinearIssueScreen(
          store: widget.store,
          issueId: issue.displayKey,
          initialSummary: issue,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Linear'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            onPressed: _loading ? null : () => _load(refresh: true),
            icon: const Icon(Icons.refresh_rounded, size: 19),
          ),
          const SizedBox(width: 8),
        ],
      ),
      body: AdaptivePageBody(
        child: RefreshIndicator(
          onRefresh: () => _load(refresh: true),
          child: ListView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 32),
            children: [
              // Search input
              TextField(
                key: const Key('linear_search_field'),
                controller: _searchController,
                textInputAction: TextInputAction.search,
                onSubmitted: _submitSearch,
                decoration: InputDecoration(
                  hintText: 'Search Linear tickets (e.g. WBS-15469)...',
                  prefixIcon: Icon(
                    Icons.search_rounded,
                    size: 18,
                    color: p.textTertiary,
                  ),
                  suffixIcon: _searchController.text.isNotEmpty ||
                          _activeSearch.isNotEmpty
                      ? IconButton(
                          icon: Icon(
                            Icons.close_rounded,
                            size: 16,
                            color: p.textTertiary,
                          ),
                          onPressed: _clearSearch,
                        )
                      : null,
                ),
                onChanged: (_) => setState(() {}),
              ),
              const SizedBox(height: 10),

              // Filter chips (hidden when active search is running)
              if (_activeSearch.isEmpty)
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: _filters.map((f) {
                      final selected = _filter == f.value;
                      return Padding(
                        padding: const EdgeInsets.only(right: 6),
                        child: GestureDetector(
                          onTap: () {
                            if (selected) return;
                            HapticFeedback.selectionClick();
                            setState(() => _filter = f.value);
                            _load();
                          },
                          child: Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 11,
                              vertical: 6,
                            ),
                            decoration: BoxDecoration(
                              color: selected
                                  ? p.surfaceRaised
                                  : Colors.transparent,
                              borderRadius:
                                  BorderRadius.circular(FleetTheme.radiusSm),
                              border: Border.all(
                                color: selected ? p.border : p.borderSubtle,
                              ),
                            ),
                            child: Text(
                              f.label,
                              style: TextStyle(
                                fontSize: 12.5,
                                fontWeight: selected
                                    ? FontWeight.w600
                                    : FontWeight.w400,
                                color: selected
                                    ? p.textPrimary
                                    : p.textSecondary,
                              ),
                            ),
                          ),
                        ),
                      );
                    }).toList(),
                  ),
                )
              else
                Row(
                  children: [
                    Text(
                      'Search: "$_activeSearch"',
                      style: TextStyle(
                        fontSize: 12.5,
                        color: p.textSecondary,
                      ),
                    ),
                    const Spacer(),
                    LinearButton(
                      label: 'Clear',
                      variant: LinearButtonVariant.ghost,
                      compact: true,
                      onPressed: _clearSearch,
                    ),
                  ],
                ),

              const SizedBox(height: 16),

              if (_error != null) ...[
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: p.signalRed.withValues(alpha: 0.10),
                    borderRadius: BorderRadius.circular(FleetTheme.radiusMd),
                    border: Border.all(
                      color: p.signalRed.withValues(alpha: 0.28),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          StatusDot(color: p.signalRed, size: 7),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              'Could not load Linear tickets',
                              style: TextStyle(
                                fontSize: 13,
                                fontWeight: FontWeight.w600,
                                color: p.signalRed,
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 6),
                      Text(
                        _error!,
                        style: TextStyle(
                          fontSize: 12.5,
                          color: p.textSecondary,
                        ),
                      ),
                      const SizedBox(height: 10),
                      LinearButton(
                        label: 'Retry',
                        variant: LinearButtonVariant.secondary,
                        compact: true,
                        onPressed: () => _load(refresh: true),
                      ),
                    ],
                  ),
                ),
              ] else if (_loading && !_loadedOnce) ...[
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 64),
                  child: Center(child: CircularProgressIndicator()),
                ),
              ] else if (_issues.isEmpty) ...[
                const SizedBox(height: 64),
                Center(
                  child: Icon(
                    Icons.confirmation_number_outlined,
                    size: 32,
                    color: p.textTertiary,
                  ),
                ),
                const SizedBox(height: 12),
                Text(
                  _activeSearch.isNotEmpty
                      ? 'No matching Linear tickets'
                      : 'No tickets in this view',
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                const SizedBox(height: 6),
                Text(
                  'Tickets are queried live through an online Mac Bridge.',
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 13, color: p.textSecondary),
                ),
              ] else ...[
                LinearSectionHeader(
                  title: _activeSearch.isNotEmpty ? 'Results' : 'Tickets',
                  count: _issues.length,
                  trailing: _loading
                      ? const SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 1.8),
                        )
                      : null,
                ),
                LinearGroup(
                  children: _issues.map((issue) {
                    final age = formatIsoAge(issue.updatedAt);
                    final meta = <String>[
                      if (issue.stateName != null) issue.stateName!,
                      if (issue.priorityLabel != null) issue.priorityLabel!,
                      if (issue.assigneeName != null) issue.assigneeName!,
                    ];
                    return InkWell(
                      onTap: () => _openIssue(issue),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 12,
                        ),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Padding(
                              padding: const EdgeInsets.only(top: 5),
                              child: StatusDot(
                                color: linearStateColor(p, issue.stateType),
                                size: 7,
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Text(
                                        issue.displayKey,
                                        style: TextStyle(
                                          fontFamily: FleetTheme.monoFont,
                                          fontSize: 12,
                                          fontWeight: FontWeight.w500,
                                          color: p.textSecondary,
                                        ),
                                      ),
                                      if (age != null) ...[
                                        const Spacer(),
                                        Text(
                                          age,
                                          style: TextStyle(
                                            fontSize: 11.5,
                                            color: p.textTertiary,
                                            fontFeatures: const [
                                              FontFeature.tabularFigures(),
                                            ],
                                          ),
                                        ),
                                      ],
                                    ],
                                  ),
                                  const SizedBox(height: 3),
                                  Text(
                                    issue.title,
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                    style: TextStyle(
                                      fontSize: 14,
                                      fontWeight: FontWeight.w500,
                                      height: 1.35,
                                      color: p.textPrimary,
                                    ),
                                  ),
                                  if (meta.isNotEmpty) ...[
                                    const SizedBox(height: 4),
                                    Text(
                                      meta.join(' · '),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(
                                        fontSize: 12,
                                        color: p.textTertiary,
                                      ),
                                    ),
                                  ],
                                ],
                              ),
                            ),
                            const SizedBox(width: 6),
                            IconButton(
                              tooltip: 'Launch mission',
                              visualDensity: VisualDensity.compact,
                              onPressed: () => showLaunchMissionSheet(
                                context,
                                widget.store,
                                initialTicket: issue.displayKey,
                              ),
                              icon: Icon(
                                Icons.bolt_rounded,
                                size: 17,
                                color: p.textSecondary,
                              ),
                            ),
                          ],
                        ),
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
