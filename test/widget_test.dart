import 'package:fleet_mobile/main.dart';
import 'package:fleet_mobile/screens/home_shell.dart';
import 'package:fleet_mobile/screens/pair_screen.dart';
import 'package:fleet_mobile/state/fleet_store.dart';
import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('FleetMobileApp shows PairScreen when unpaired', (tester) async {
    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      enableSse: false,
    );
    await tester.pumpWidget(FleetMobileApp(store: store));
    await tester.pumpAndSettle();

    expect(find.byType(PairScreen), findsOneWidget);
    expect(find.text('Fleet Hub Mobile'), findsOneWidget);
  });

  testWidgets('FleetMobileApp shows HomeShell when connected', (tester) async {
    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: const FleetState(),
    );

    await tester.pumpWidget(FleetMobileApp(store: store));
    await tester.pumpAndSettle();

    expect(find.byType(HomeShell), findsOneWidget);
    expect(find.text('Inbox'), findsWidgets);
    expect(find.text('Missions'), findsOneWidget);
    expect(find.text('Fleet'), findsOneWidget);
  });
}
