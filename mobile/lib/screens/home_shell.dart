import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../services/push_service.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';
import 'coordinator_chat_screen.dart';
import 'fleet_screen.dart';
import 'health_screen.dart';
import 'inbox_screen.dart';
import 'linear_screen.dart';
import 'mission_detail_screen.dart';
import 'missions_screen.dart';

/// Bespoke Linear/Raycast adaptive shell — ultra-clean monochrome sidebar on
/// wide screens (>680px) and hairline bottom bar on compact screens.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key, required this.store});

  final FleetStore store;

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> with WidgetsBindingObserver {
  int _selectedIndex = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.store.addListener(_onStoreChanged);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _handlePendingNotificationTap();
    });
  }

  @override
  void dispose() {
    widget.store.removeListener(_onStoreChanged);
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  void _onStoreChanged() {
    if (!mounted) return;
    if (widget.store.pendingNotificationTap != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _handlePendingNotificationTap();
      });
    }
  }

  void _handlePendingNotificationTap() {
    final target = widget.store.consumePendingNotificationTap();
    if (target == null) return;
    _routeToNotification(target);
  }

  void _routeToNotification(PushNotificationTarget target) {
    switch (target.kind) {
      case 'escalation':
      case 'notice':
        _selectTab(0);
        return;
      case 'coordinator_chat':
        _selectTab(0);
        Navigator.of(context).push(
          MaterialPageRoute<void>(
            builder: (_) => CoordinatorChatScreen(store: widget.store),
          ),
        );
        return;
      case 'machine_offline':
      case 'watchdog_paused':
        _selectTab(4);
        return;
      case 'mission_done':
      case 'mission_failed':
        _selectTab(1);
        final missionId = target.missionId;
        if (missionId != null && missionId.isNotEmpty) {
          for (final m in widget.store.state.missions) {
            final slugOk = target.slug == null ||
                target.slug!.isEmpty ||
                m.repoSlug == target.slug;
            if (m.id == missionId && slugOk) {
              Navigator.of(context).push(
                MaterialPageRoute<void>(
                  builder: (_) => MissionDetailScreen(
                    store: widget.store,
                    summary: m,
                  ),
                ),
              );
              break;
            }
          }
        }
        return;
      default:
        _selectTab(0);
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      widget.store.onAppResumed();
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      widget.store.onAppPaused();
    }
  }

  void _selectTab(int idx) {
    if (_selectedIndex == idx) return;
    HapticFeedback.selectionClick();
    setState(() => _selectedIndex = idx);
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final store = widget.store;
        final p = FleetPalette.of(context);
        final openCount = store.state.openEscalationCount;
        final queueCount = store.state.queue.length;

        final screens = [
          InboxScreen(store: store, onNavigateTab: _selectTab),
          MissionsScreen(store: store),
          LinearScreen(store: store),
          HealthScreen(store: store),
          FleetScreen(store: store),
        ];

        final navItems = [
          (
            label: 'Inbox',
            icon: Icons.inbox_outlined,
            activeIcon: Icons.inbox_rounded,
            count: openCount,
          ),
          (
            label: 'Missions',
            icon: Icons.bolt_outlined,
            activeIcon: Icons.bolt_rounded,
            count: queueCount,
          ),
          (
            label: 'Linear',
            icon: Icons.confirmation_number_outlined,
            activeIcon: Icons.confirmation_number_rounded,
            count: 0,
          ),
          (
            label: 'Health',
            icon: Icons.monitor_heart_outlined,
            activeIcon: Icons.monitor_heart_rounded,
            count: 0,
          ),
          (
            label: 'Fleet',
            icon: Icons.dns_outlined,
            activeIcon: Icons.dns_rounded,
            count: 0,
          ),
        ];

        final update = store.availableUpdate;
        final content = Column(
          children: [
            if (update != null)
              Container(
                key: const Key('ota_update_banner'),
                decoration: BoxDecoration(
                  color: p.surfaceRaised,
                  border: Border(bottom: BorderSide(color: p.border)),
                ),
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 8,
                ),
                child: SafeArea(
                  bottom: false,
                  child: Row(
                    children: [
                      StatusDot(color: p.signalGreen, size: 7, glow: true),
                      const SizedBox(width: 9),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              store.updateBusy
                                  ? 'Downloading ${update.displayVersion}${store.updateProgress != null ? ' (${store.updateProgress}%)' : '...'}'
                                  : 'Update ${update.displayVersion} ready',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 12.5,
                                fontWeight: FontWeight.w600,
                                color: p.textPrimary,
                              ),
                            ),
                            if (store.updateMessage != null)
                              Text(
                                store.updateMessage!,
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontSize: 11.5,
                                  color: p.signalAmber,
                                ),
                              )
                            else if (update.notes != null &&
                                update.notes!.isNotEmpty)
                              Text(
                                update.notes!,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontSize: 11.5,
                                  color: p.textSecondary,
                                ),
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 8),
                      LinearButton(
                        key: const Key('ota_install_btn'),
                        label: store.updateBusy ? 'Installing' : 'Install',
                        compact: true,
                        loading: store.updateBusy,
                        onPressed: store.updateBusy
                            ? null
                            : () async {
                                try {
                                  await store.installAvailableUpdate();
                                } catch (_) {
                                  // Error surfaced inline in store.updateMessage.
                                }
                              },
                      ),
                      if (!store.updateBusy) ...[
                        const SizedBox(width: 4),
                        GestureDetector(
                          key: const Key('ota_dismiss_btn'),
                          onTap: store.dismissAvailableUpdate,
                          child: Padding(
                            padding: const EdgeInsets.all(4),
                            child: Icon(
                              Icons.close_rounded,
                              size: 16,
                              color: p.textTertiary,
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            if (store.error != null)
              Container(
                color: p.signalRed.withValues(alpha: 0.12),
                padding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 8,
                ),
                child: SafeArea(
                  bottom: false,
                  child: Row(
                    children: [
                      StatusDot(color: p.signalRed, size: 7),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          store.error!,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 12.5, color: p.signalRed),
                        ),
                      ),
                      LinearButton(
                        label: 'Retry',
                        variant: LinearButtonVariant.ghost,
                        compact: true,
                        onPressed: () => store.refresh(bypassEtag: true),
                      ),
                      GestureDetector(
                        onTap: store.clearError,
                        child: Padding(
                          padding: const EdgeInsets.all(4),
                          child: Icon(
                            Icons.close_rounded,
                            size: 16,
                            color: p.signalRed,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            Expanded(
              child: IndexedStack(index: _selectedIndex, children: screens),
            ),
          ],
        );

        return LayoutBuilder(
          builder: (context, constraints) {
            final useSidebar = constraints.maxWidth > FleetTheme.railBreakpoint;
            if (useSidebar) {
              return Scaffold(
                body: Row(
                  children: [
                    Container(
                      width: 196,
                      color: p.surface,
                      child: SafeArea(
                        right: false,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Padding(
                              padding: const EdgeInsets.fromLTRB(16, 18, 16, 18),
                              child: Row(
                                children: [
                                  Icon(
                                    Icons.hub_outlined,
                                    size: 18,
                                    color: p.textPrimary,
                                  ),
                                  const SizedBox(width: 8),
                                  Expanded(
                                    child: Text(
                                      'Pactory',
                                      style: TextStyle(
                                        fontSize: 14,
                                        fontWeight: FontWeight.w600,
                                        letterSpacing: -0.2,
                                        color: p.textPrimary,
                                      ),
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                  StatusDot(
                                    color: store.sseConnected
                                        ? p.signalGreen
                                        : p.signalAmber,
                                    size: 6.5,
                                    glow: store.sseConnected,
                                  ),
                                ],
                              ),
                            ),
                            Padding(
                              padding: const EdgeInsets.symmetric(horizontal: 10),
                              child: Column(
                                children: [
                                  for (var i = 0; i < navItems.length; i++)
                                    _SidebarNavItem(
                                      label: navItems[i].label,
                                      icon: _selectedIndex == i
                                          ? navItems[i].activeIcon
                                          : navItems[i].icon,
                                      count: navItems[i].count,
                                      selected: _selectedIndex == i,
                                      onTap: () => _selectTab(i),
                                    ),
                                ],
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    VerticalDivider(width: 1, thickness: 1, color: p.borderSubtle),
                    Expanded(child: content),
                  ],
                ),
              );
            }

            return Scaffold(
              body: content,
              bottomNavigationBar: Container(
                decoration: BoxDecoration(
                  color: p.surface,
                  border: Border(top: BorderSide(color: p.borderSubtle)),
                ),
                child: SafeArea(
                  top: false,
                  child: SizedBox(
                    height: 58,
                    child: Row(
                      children: [
                        for (var i = 0; i < navItems.length; i++)
                          Expanded(
                            child: _BottomNavItem(
                              label: navItems[i].label,
                              icon: _selectedIndex == i
                                  ? navItems[i].activeIcon
                                  : navItems[i].icon,
                              count: navItems[i].count,
                              selected: _selectedIndex == i,
                              onTap: () => _selectTab(i),
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
              ),
            );
          },
        );
      },
    );
  }
}

class _SidebarNavItem extends StatelessWidget {
  const _SidebarNavItem({
    required this.label,
    required this.icon,
    required this.count,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final IconData icon;
  final int count;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 2),
      child: Material(
        color: selected ? p.surfaceRaised : Colors.transparent,
        borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(FleetTheme.radiusSm),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            child: Row(
              children: [
                Icon(
                  icon,
                  size: 17,
                  color: selected ? p.textPrimary : p.textTertiary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    label,
                    style: TextStyle(
                      fontSize: 13.5,
                      fontWeight: selected ? FontWeight.w500 : FontWeight.w400,
                      color: selected ? p.textPrimary : p.textSecondary,
                    ),
                  ),
                ),
                if (count > 0)
                  Text(
                    '$count',
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: selected ? p.textPrimary : p.textTertiary,
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _BottomNavItem extends StatelessWidget {
  const _BottomNavItem({
    required this.label,
    required this.icon,
    required this.count,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final IconData icon;
  final int count;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = FleetPalette.of(context);
    final color = selected ? p.textPrimary : p.textTertiary;
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Stack(
            clipBehavior: Clip.none,
            children: [
              Icon(icon, size: 21, color: color),
              if (count > 0)
                Positioned(
                  right: -8,
                  top: -4,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                    decoration: BoxDecoration(
                      color: p.primaryBg,
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Text(
                      '$count',
                      style: TextStyle(
                        fontSize: 9.5,
                        fontWeight: FontWeight.w700,
                        color: p.primaryFg,
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 3),
          Text(
            label,
            style: TextStyle(
              fontSize: 11,
              fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}
