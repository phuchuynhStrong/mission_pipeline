import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import 'fleet_screen.dart';
import 'inbox_screen.dart';
import 'missions_screen.dart';

/// Adaptive top-level navigation shell: NavigationBar on compact screens,
/// NavigationRail on wide screens (>680px), plus persistent connection banner.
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
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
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
        final openCount = store.state.openEscalationCount;
        final queueCount = store.state.queue.length;
        final scheme = Theme.of(context).colorScheme;

        final screens = [
          InboxScreen(store: store),
          MissionsScreen(store: store),
          FleetScreen(store: store),
        ];

        final content = Column(
          children: [
            if (store.error != null)
              Material(
                color: scheme.errorContainer,
                child: SafeArea(
                  bottom: false,
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 8,
                    ),
                    child: Row(
                      children: [
                        Icon(
                          Icons.cloud_off_rounded,
                          size: 18,
                          color: scheme.onErrorContainer,
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            store.error!,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 12.5,
                              color: scheme.onErrorContainer,
                            ),
                          ),
                        ),
                        TextButton(
                          onPressed: () => store.refresh(bypassEtag: true),
                          child: Text(
                            'Retry',
                            style: TextStyle(color: scheme.onErrorContainer),
                          ),
                        ),
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          tooltip: 'Dismiss',
                          onPressed: store.clearError,
                          icon: Icon(
                            Icons.close_rounded,
                            size: 16,
                            color: scheme.onErrorContainer,
                          ),
                        ),
                      ],
                    ),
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
            final useRail = constraints.maxWidth > FleetTheme.railBreakpoint;
            if (useRail) {
              return Scaffold(
                body: Row(
                  children: [
                    NavigationRail(
                      selectedIndex: _selectedIndex,
                      onDestinationSelected: _selectTab,
                      labelType: NavigationRailLabelType.all,
                      destinations: [
                        NavigationRailDestination(
                          icon: Badge(
                            isLabelVisible: openCount > 0,
                            label: Text('$openCount'),
                            child: const Icon(Icons.inbox_outlined),
                          ),
                          selectedIcon: Badge(
                            isLabelVisible: openCount > 0,
                            label: Text('$openCount'),
                            child: const Icon(Icons.inbox_rounded),
                          ),
                          label: const Text('Inbox'),
                        ),
                        NavigationRailDestination(
                          icon: Badge(
                            isLabelVisible: queueCount > 0,
                            label: Text('$queueCount'),
                            child: const Icon(Icons.rocket_launch_outlined),
                          ),
                          selectedIcon: Badge(
                            isLabelVisible: queueCount > 0,
                            label: Text('$queueCount'),
                            child: const Icon(Icons.rocket_launch_rounded),
                          ),
                          label: const Text('Missions'),
                        ),
                        const NavigationRailDestination(
                          icon: Icon(Icons.dns_outlined),
                          selectedIcon: Icon(Icons.dns_rounded),
                          label: Text('Fleet'),
                        ),
                      ],
                    ),
                    const VerticalDivider(width: 1),
                    Expanded(child: content),
                  ],
                ),
              );
            }

            return Scaffold(
              body: content,
              bottomNavigationBar: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Divider(height: 1),
                  NavigationBar(
                    selectedIndex: _selectedIndex,
                    onDestinationSelected: _selectTab,
                    destinations: [
                      NavigationDestination(
                        icon: Badge(
                          isLabelVisible: openCount > 0,
                          label: Text('$openCount'),
                          child: const Icon(Icons.inbox_outlined),
                        ),
                        selectedIcon: Badge(
                          isLabelVisible: openCount > 0,
                          label: Text('$openCount'),
                          child: const Icon(Icons.inbox_rounded),
                        ),
                        label: 'Inbox',
                      ),
                      NavigationDestination(
                        icon: Badge(
                          isLabelVisible: queueCount > 0,
                          label: Text('$queueCount'),
                          child: const Icon(Icons.rocket_launch_outlined),
                        ),
                        selectedIcon: Badge(
                          isLabelVisible: queueCount > 0,
                          label: Text('$queueCount'),
                          child: const Icon(Icons.rocket_launch_rounded),
                        ),
                        label: 'Missions',
                      ),
                      const NavigationDestination(
                        icon: Icon(Icons.dns_outlined),
                        selectedIcon: Icon(Icons.dns_rounded),
                        label: 'Fleet',
                      ),
                    ],
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }
}
