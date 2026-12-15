import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:fleet_mobile/build_info.dart';
import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:fleet_mobile/screens/fleet_screen.dart';
import 'package:fleet_mobile/services/ota_updater.dart';
import 'package:fleet_mobile/state/fleet_store.dart';
import 'package:fleet_mobile/theme/fleet_theme.dart';

void main() {
  test('AppBuildInfo.formatVersion combines version, build, and short commit', () {
    expect(
      AppBuildInfo.formatVersion(
        installed: const InstalledAppVersion(versionName: '1.2.0', buildNumber: 6),
        commitOverride: 'C4829BCF1716824690A09A21D9551B56A5774618',
      ),
      'v1.2.0+6 · c4829bc',
    );

    expect(
      AppBuildInfo.formatVersion(
        installed: const InstalledAppVersion(versionName: '1.2.0', buildNumber: 6),
        commitOverride: '',
      ),
      'v1.2.0+6',
    );
  });

  test('ServerBuildInfo parses version and commit from FleetState and BootstrapInfo', () {
    final state = FleetState.fromJson({
      'mode': 'hub',
      'build': {'version': '0.8.0', 'commit': 'c4829bc'},
    });
    expect(state.serverBuild, isNotNull);
    expect(state.serverBuild!.version, '0.8.0');
    expect(state.serverBuild!.commit, 'c4829bc');
    expect(state.serverBuild!.displayLabel, 'v0.8.0 · c4829bc');

    final bootstrap = BootstrapInfo.fromJson({
      'api_version': 1,
      'mode': 'hub',
      'build': {'version': '0.8.0', 'commit': 'c4829bc'},
      'features': {'ota': true},
    });
    expect(bootstrap.serverBuild?.displayLabel, 'v0.8.0 · c4829bc');
  });

  testWidgets('FleetScreen shows App and Hub version rows', (tester) async {
    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: FleetState.fromJson({
        'mode': 'hub',
        'build': {'version': '0.8.0', 'commit': 'c4829bc'},
        'machines': [],
        'coordinator': {'online_machines': 0, 'total_machines': 0},
      }),
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: FleetTheme.dark(),
        home: FleetScreen(store: store),
      ),
    );
    await tester.pumpAndSettle();

    await tester.scrollUntilVisible(
      find.byKey(const Key('fleet_app_version_row')),
      200,
    );
    expect(find.byKey(const Key('fleet_app_version_row')), findsOneWidget);
    expect(find.byKey(const Key('fleet_hub_version_row')), findsOneWidget);
    expect(find.text('v0.8.0 · c4829bc'), findsOneWidget);
  });
}
