import 'dart:convert';

import 'package:fleet_mobile/api/hub_client.dart';
import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:fleet_mobile/screens/escalation_review_screen.dart';
import 'package:fleet_mobile/screens/inbox_screen.dart';
import 'package:fleet_mobile/state/fleet_store.dart';
import 'package:fleet_mobile/theme/fleet_theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Widget _wrapApp(Widget child) {
  return MaterialApp(
    theme: FleetTheme.dark(),
    home: child,
  );
}

FleetStore _makeStoreWithMock(
  MockClient mock,
  Map<String, dynamic> stateJson,
) {
  final store = FleetStore(
    storage: InMemoryConnectionStorage(),
    enableSse: false,
    clientFactory: (url, token) => HubClient(
      baseUrl: url,
      token: token,
      httpClient: mock,
    ),
  );
  store.seedForTest(
    config: const ConnectionConfig(
      hubUrl: 'https://hub.example.com',
      token: 'tok',
      authMode: AuthMode.direct,
    ),
    state: FleetState.fromJson(stateJson),
  );
  return store;
}

void main() {
  group('Inkdrop UX models & HubClient', () {
    test('EscalationItem parses triage_status, pinned, checklist, and defaults cleanly', () {
      final full = EscalationItem.fromJson({
        'id': 'esc-ink-1',
        'station': 'qa_confirm',
        'mission': {'repo_slug': 'web', 'id': 'm1', 'ticket': 'ENG-42'},
        'question': 'Verify Owner Page?',
        'status': 'open',
        'triage_status': 'on_hold',
        'pinned': true,
        'checklist': {'done': 2, 'total': 4},
      });
      expect(full.triageStatus, 'on_hold');
      expect(full.isOnHold, isTrue);
      expect(full.pinned, isTrue);
      expect(full.hasChecklist, isTrue);
      expect(full.checklist!.done, 2);
      expect(full.checklist!.total, 4);
      expect(full.checklist!.progress, closeTo(0.5, 0.001));
      expect(full.checklist!.isComplete, isFalse);

      // Backwards-compatible defaults when fields are absent
      final legacy = EscalationItem.fromJson({
        'id': 'esc-legacy',
        'station': 'validate',
        'question': 'Legacy item?',
        'status': 'open',
      });
      expect(legacy.triageStatus, 'active');
      expect(legacy.isOnHold, isFalse);
      expect(legacy.pinned, isFalse);
      expect(legacy.hasChecklist, isFalse);
      expect(legacy.checklist, isNull);
    });

    test('ItemDetailMeta parses editable and checklist items', () {
      final meta = ItemDetailMeta.fromJson({
        'detail_path': '/files/web/m1/owner_page.md',
        'filename': 'owner_page.md',
        'kind': 'markdown',
        'content_type': 'text/plain; charset=utf-8',
        'editable': true,
        'current_sha256': 'abc123',
        'checklist': {
          'done': 1,
          'total': 2,
          'items': [
            {'line_index': 2, 'checked': true, 'text': 'Run unit tests', 'indent': 0},
            {'line_index': 3, 'checked': false, 'text': 'Verify mobile', 'indent': 0},
          ],
        },
      });
      expect(meta.editable, isTrue);
      expect(meta.checklist, isNotNull);
      expect(meta.checklist!.done, 1);
      expect(meta.checklist!.total, 2);
      expect(meta.checklist!.items.length, 2);
      expect(meta.checklist!.items[1].lineIndex, 3);
      expect(meta.checklist!.items[1].text, 'Verify mobile');
    });

    test('HubClient sends toggleItemChecklist, updateItemTriage, and editItemDetail requests', () async {
      final requests = <http.Request>[];
      final mock = MockClient((req) async {
        requests.add(req);
        return http.Response(jsonEncode({'ok': true}), 200);
      });
      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      await client.toggleItemChecklist(
        'item-1',
        lineIndex: 3,
        checked: true,
        baseSha256: 'sha-1',
      );
      await client.updateItemTriage(
        'item-1',
        triageStatus: 'on_hold',
        pinned: true,
      );
      await client.editItemDetail(
        'item-1',
        content: '# Updated\n',
        baseSha256: 'sha-1',
        note: 'Fixed typo',
        action: 'answer',
      );

      expect(requests.length, 3);
      expect(requests[0].method, 'POST');
      expect(requests[0].url.path, '/api/items/item-1/checklist-toggle');
      expect(jsonDecode(requests[0].body), {
        'line_index': 3,
        'checked': true,
        'base_sha256': 'sha-1',
      });

      expect(requests[1].method, 'PATCH');
      expect(requests[1].url.path, '/api/items/item-1/triage');
      expect(jsonDecode(requests[1].body), {
        'triage_status': 'on_hold',
        'pinned': true,
      });

      expect(requests[2].method, 'POST');
      expect(requests[2].url.path, '/api/items/item-1/detail-edit');
      expect(jsonDecode(requests[2].body), {
        'content': '# Updated\n',
        'base_sha256': 'sha-1',
        'action': 'answer',
        'note': 'Fixed typo',
      });
    });
  });

  group('Inkdrop UX widgets', () {
    testWidgets('InboxScreen renders checklist progress pill, On Hold badge, and Pinned icon', (tester) async {
      final mock = MockClient((req) async => http.Response('{}', 200));
      final store = _makeStoreWithMock(mock, {
        'items': [
          {
            'id': 'item-owner-1',
            'station': 'qa_confirm',
            'mission': {'repo_slug': 'web', 'id': 'm1', 'ticket': 'ENG-99', 'title': 'Owner Page'},
            'question': 'Sign off Owner Page checklist?',
            'status': 'open',
            'triage_status': 'on_hold',
            'pinned': true,
            'checklist': {'done': 2, 'total': 4},
          },
        ],
        'missions': [],
        'notices': [],
      });

      await tester.pumpWidget(_wrapApp(Scaffold(body: InboxScreen(store: store))));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('checklist_pill_item-owner-1')), findsOneWidget);
      expect(find.text('2/4'), findsOneWidget);
      expect(find.byKey(const Key('on_hold_badge_item-owner-1')), findsOneWidget);
      expect(find.text('On Hold'), findsOneWidget);
      expect(find.byKey(const Key('pinned_badge_item-owner-1')), findsOneWidget);
    });

    testWidgets('EscalationReviewScreen renders interactive checklist and toggles checkbox via API', (tester) async {
      Map<String, dynamic>? lastToggleBody;
      final mock = MockClient((req) async {
        if (req.url.path == '/api/items/item-cl-1/detail' && req.url.queryParameters['meta'] == '1') {
          return http.Response(
            jsonEncode({
              'detail_path': '/files/web/m1/owner_page.md',
              'filename': 'owner_page.md',
              'kind': 'markdown',
              'content_type': 'text/plain; charset=utf-8',
              'editable': true,
              'current_sha256': 'sha-initial',
              'checklist': {
                'done': 1,
                'total': 2,
                'items': [
                  {'line_index': 2, 'checked': true, 'text': 'Unit tests pass', 'indent': 0},
                  {'line_index': 3, 'checked': false, 'text': 'Verify mobile build', 'indent': 0},
                ],
              },
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        if (req.url.path == '/api/items/item-cl-1/detail') {
          return http.Response(
            '# Owner Page\n\n- [x] Unit tests pass\n- [ ] Verify mobile build\n',
            200,
            headers: {'content-type': 'text/plain; charset=utf-8'},
          );
        }
        if (req.url.path == '/api/items/item-cl-1/checklist-toggle') {
          lastToggleBody = jsonDecode(req.body) as Map<String, dynamic>;
          return http.Response(
            jsonEncode({
              'ok': true,
              'sha256': 'sha-after',
              'line_index': 3,
              'checked': true,
              'changed': true,
              'checklist': {
                'done': 2,
                'total': 2,
                'items': [
                  {'line_index': 2, 'checked': true, 'text': 'Unit tests pass', 'indent': 0},
                  {'line_index': 3, 'checked': true, 'text': 'Verify mobile build', 'indent': 0},
                ],
              },
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        return http.Response(jsonEncode({'items': [], 'missions': [], 'notices': []}), 200);
      });

      final itemJson = {
        'id': 'item-cl-1',
        'station': 'qa_confirm',
        'mission': {'repo_slug': 'web', 'id': 'm1', 'ticket': 'ENG-100', 'title': 'Owner Sign-Off'},
        'question': 'Review Owner Page?',
        'detail_path': '/files/web/m1/owner_page.md',
        'status': 'open',
      };
      final store = _makeStoreWithMock(mock, {
        'items': [itemJson],
        'missions': [],
        'notices': [],
      });

      await tester.pumpWidget(
        _wrapApp(
          EscalationReviewScreen(
            store: store,
            item: EscalationItem.fromJson(itemJson),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('review_interactive_checklist')), findsOneWidget);
      expect(find.text('Checklist (1/2)'), findsOneWidget);
      expect(find.byKey(const Key('checklist_item_3')), findsOneWidget);

      await tester.tap(find.byKey(const Key('checklist_item_3')));
      await tester.pumpAndSettle();

      expect(lastToggleBody, isNotNull);
      expect(lastToggleBody!['line_index'], 3);
      expect(lastToggleBody!['checked'], isTrue);
      expect(lastToggleBody!['base_sha256'], 'sha-initial');
      expect(find.text('Checklist (2/2)'), findsOneWidget);
    });
  });
}
