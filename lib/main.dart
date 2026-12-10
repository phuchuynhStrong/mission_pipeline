import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:marionette_flutter/marionette_flutter.dart';

import 'screens/home_shell.dart';
import 'screens/pair_screen.dart';
import 'state/fleet_store.dart';
import 'theme/fleet_theme.dart';

void main() {
  final isFlutterTest = !kIsWeb && Platform.environment.containsKey('FLUTTER_TEST');
  if (!kReleaseMode && !isFlutterTest) {
    MarionetteBinding.ensureInitialized();
  } else {
    WidgetsFlutterBinding.ensureInitialized();
  }
  runApp(const FleetMobileApp());
}

class FleetMobileApp extends StatefulWidget {
  const FleetMobileApp({super.key, FleetStore? store})
    : _providedStore = store;

  final FleetStore? _providedStore;

  @override
  State<FleetMobileApp> createState() => _FleetMobileAppState();
}

class _FleetMobileAppState extends State<FleetMobileApp> {
  late final FleetStore _store;
  late final bool _ownsStore;

  @override
  void initState() {
    super.initState();
    _ownsStore = widget._providedStore == null;
    _store = widget._providedStore ?? FleetStore();
    if (!_store.initialized) {
      _store.init();
    }
  }

  @override
  void dispose() {
    if (_ownsStore) {
      _store.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: _store,
      builder: (context, _) {
        return MaterialApp(
          title: 'Fleet Hub Mobile',
          debugShowCheckedModeBanner: false,
          theme: FleetTheme.light(),
          darkTheme: FleetTheme.dark(),
          themeMode: _store.themeMode,
          home: !_store.initialized
              ? const Scaffold(
                  body: Center(child: CircularProgressIndicator()),
                )
              : _store.isConnected
                  ? HomeShell(store: _store)
                  : PairScreen(store: _store),
        );
      },
    );
  }
}
