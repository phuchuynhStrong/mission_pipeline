import 'package:flutter/material.dart';

import '../state/fleet_store.dart';
import 'fleet_screen.dart';
import 'inbox_screen.dart';
import 'missions_screen.dart';

/// Top-level navigation shell with Inbox, Missions, and Fleet tabs.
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

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final openCount = widget.store.state.openEscalationCount;
        final queueCount = widget.store.state.queue.length;

        final screens = [
          InboxScreen(store: widget.store),
          MissionsScreen(store: widget.store),
          FleetScreen(store: widget.store),
        ];

        return Scaffold(
          body: IndexedStack(index: _selectedIndex, children: screens),
          bottomNavigationBar: NavigationBar(
            selectedIndex: _selectedIndex,
            onDestinationSelected: (idx) =>
                setState(() => _selectedIndex = idx),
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
                  child: const Icon(Icons.inbox),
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
                  child: const Icon(Icons.rocket_launch),
                ),
                label: 'Missions',
              ),
              const NavigationDestination(
                icon: Icon(Icons.dns_outlined),
                selectedIcon: Icon(Icons.dns),
                label: 'Fleet',
              ),
            ],
          ),
        );
      },
    );
  }
}
