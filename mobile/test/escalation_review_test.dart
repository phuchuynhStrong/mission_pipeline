import 'dart:convert';
import 'dart:typed_data';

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

/// Valid 1x1 transparent PNG bytes for testing image artifacts & visual options.
final Uint8List _tinyPngBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=',
);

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
  group('Plannotator review data models', () {
    test('EscalationItem parses detail_snapshot, thread, discussing, and answer annotations', () {
      final item = EscalationItem.fromJson({
        'id': 'esc-plan-1',
        'station': 'review',
        'mission': {
          'repo_slug': 'app',
          'id': 'm1',
          'ticket': 'WBS-101',
          'title': 'Split review',
        },
        'question': 'Approve architecture?',
        'options': [
          {
            'label': 'Option A',
            'image_path': '/files/opt-a.png',
            'caption': 'Compact layout',
          },
          'Option B',
        ],
        'recommendation': 'Option A',
        'detail_path': '/files/changes.diff',
        'detail_snapshot': {
          'sha256': 'deadbeef',
          'size': 1024,
          'file': 'esc-plan-1.snapshot',
          'captured_at': '2026-12-15T08:00:00Z',
        },
        'status': 'open',
        'discussing': true,
        'thread': [
          {
            'id': 'msg-1',
            'role': 'user',
            'text': 'Check line 12',
            'at': '2026-12-15T08:01:00Z',
            'status': 'sent',
            'annotations': [
              {
                'kind': 'line',
                'file': 'auth.mjs',
                'line_start': 12,
                'line_end': 14,
                'quote': 'return ok;',
                'comment': 'Guard null token',
                'version': 'sent',
              },
            ],
          },
          {
            'id': 'msg-2',
            'role': 'agent',
            'text': 'Added null guard in commit abc123.',
            'at': '2026-12-15T08:02:00Z',
            'status': 'sent',
          },
        ],
        'answer': {
          'text': 'Approved with note',
          'at': '2026-12-15T08:03:00Z',
          'annotations': [
            {
              'kind': 'image_pin',
              'file': 'screen.png',
              'x_pct': 42.5,
              'y_pct': 68.2,
              'pin': 1,
              'comment': 'Increase contrast here',
            },
          ],
        },
      });

      expect(item.hasSnapshot, isTrue);
      expect(item.detailSnapshot?.sha256, 'deadbeef');
      expect(item.hasVisualOptions, isTrue);
      expect(item.structuredOptions.first.caption, 'Compact layout');
      expect(item.discussing, isTrue);
      expect(item.discussion, hasLength(2));
      expect(item.discussion.first.isUser, isTrue);
      expect(item.discussion.first.annotations.single.locationLabel, 'auth.mjs:L12–L14');
      expect(item.discussion.last.isAgent, isTrue);
      expect(item.answerAnnotations.single.isImagePin, isTrue);
      expect(
        item.answerAnnotations.single.locationLabel,
        'screen.png · Pin #1 (42.5%, 68.2%)',
      );
    });

    test('GuidedReviewResponse parses coverage, hunks, and uncovered diffs', () {
      final res = GuidedReviewResponse.fromJson({
        'version': 'current',
        'diff_found': true,
        'diff_path': '/files/changes.diff',
        'review': {
          'schema': 'guided-review/v1',
          'title': 'Auth Cleanup',
          'summary': 'Simplifies token verification.',
          'sections': [],
        },
        'coverage': {
          'total_diff_files': 2,
          'covered_files': ['src/auth.mjs'],
          'uncovered_files': ['src/extra.mjs'],
          'unknown_files': [],
          'verified': false,
          'sections': [
            {
              'id': 's1',
              'title': '1. Auth middleware',
              'summary': 'Core check',
              'files': [
                {
                  'path': 'src/auth.mjs',
                  'status': 'modified',
                  'in_diff': true,
                  'note': 'Uses timingSafeEqual',
                  'hunks_data': [
                    {
                      'header': '@@ -10,3 +15,5 @@ export function check()',
                      'lines': [' const a = 1;', '+const b = 2;'],
                    },
                  ],
                },
              ],
            },
          ],
          'uncovered_diffs': [
            {
              'path': 'src/extra.mjs',
              'status': 'added',
              'hunks': [
                {
                  'header': '@@ -0,0 +1,2 @@',
                  'lines': ['+export const x = 1;'],
                },
              ],
            },
          ],
        },
      });

      expect(res.title, 'Auth Cleanup');
      expect(res.coverage.verified, isFalse);
      expect(res.coverage.sections.single.files.single.hunksData.single.newStartLine, 15);
      expect(res.coverage.uncoveredDiffs.single.path, 'src/extra.mjs');
    });
  });

  group('HubClient Plannotator endpoints', () {
    test('fetches detail meta, sent snapshot, guided review, option image, and posts annotations', () async {
      final calls = <String>[];
      Map<String, dynamic>? postedAnswerBody;

      final mock = MockClient((req) async {
        calls.add('${req.method} ${req.url.path}?${req.url.query}');
        if (req.url.path == '/api/items/esc-1/detail' &&
            req.url.queryParameters['meta'] == '1') {
          return http.Response(
            jsonEncode({
              'filename': 'changes.diff',
              'kind': 'diff',
              'content_type': 'text/plain; charset=utf-8',
              'stale': true,
              'snapshot_available': true,
              'live_exists': true,
              'version': req.url.queryParameters['version'] ?? 'current',
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        if (req.url.path == '/api/items/esc-1/detail') {
          return http.Response(
            '+line 1\n+line 2',
            200,
            headers: {
              'content-type': 'text/plain; charset=utf-8',
              'x-detail-version': req.url.queryParameters['version'] ?? 'current',
              'x-detail-stale': '1',
              'x-detail-snapshot-available': '1',
              'x-detail-filename': 'changes.diff',
            },
          );
        }
        if (req.url.path == '/api/items/esc-1/option-image') {
          return http.Response.bytes(
            _tinyPngBytes,
            200,
            headers: {'content-type': 'image/png'},
          );
        }
        if (req.url.path == '/api/items/esc-1/guided-review') {
          return http.Response(
            jsonEncode({
              'version': 'sent',
              'diff_found': true,
              'review': {'title': 'Walkthrough', 'sections': []},
              'coverage': {
                'total_diff_files': 1,
                'covered_files': ['a.dart'],
                'uncovered_files': [],
                'unknown_files': [],
                'verified': true,
                'sections': [],
                'uncovered_diffs': [],
              },
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }
        if (req.url.path == '/api/items/esc-1/answer') {
          postedAnswerBody = jsonDecode(req.body) as Map<String, dynamic>;
          return http.Response(jsonEncode({'ok': true}), 200);
        }
        return http.Response('not found', 404);
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      final meta = await client.fetchItemDetailMeta('esc-1', version: 'sent', machineId: 'mac-1');
      expect(meta.stale, isTrue);
      expect(meta.snapshotAvailable, isTrue);

      final detail = await client.fetchItemDetail('esc-1', version: 'sent', machineId: 'mac-1');
      expect(detail.detailVersion, 'sent');
      expect(detail.stale, isTrue);
      expect(detail.filename, 'changes.diff');

      final imgBytes = await client.fetchOptionImage('esc-1', 0, machineId: 'mac-1');
      expect(imgBytes, _tinyPngBytes);

      final guided = await client.fetchItemGuidedReview('esc-1', version: 'sent');
      expect(guided.coverage.verified, isTrue);

      await client.answerEscalation(
        'esc-1',
        '',
        annotations: const [
          DraftAnnotation(
            kind: 'line',
            file: 'changes.diff',
            lineStart: 2,
            lineEnd: 2,
            quote: '+line 2',
            comment: 'Rename variable',
            version: 'sent',
          ),
        ],
      );
      expect(postedAnswerBody?['text'], 'See 1 inline annotation');
      expect((postedAnswerBody?['annotations'] as List).single['line_start'], 2);

      client.dispose();
    });
  });

  group('Inbox visual options & Plannotator EscalationReviewScreen', () {
    testWidgets('CompactEscalationCard renders visual options with captions and opens lightbox', (tester) async {
      final stateJson = {
        'mode': 'hub',
        'items': [
          {
            'id': 'esc-vis',
            'station': 'ui_review',
            'mission': {'repo_slug': 'app', 'id': 'm1', 'ticket': 'WBS-200'},
            'question': 'Pick card density for Inbox',
            'options': [
              {
                'label': 'Compact',
                'image_path': '/files/compact.png',
                'caption': 'Fits 4 cards above the fold',
              },
              {
                'label': 'Spacious',
                'image_path': '/files/spacious.png',
                'caption': 'Extra breathing room',
              },
            ],
            'recommendation': 'Compact',
            'detail_path': '/files/changes.diff',
            'status': 'open',
            'machine_id': 'mac-1',
          },
        ],
      };

      final mock = MockClient((req) async {
        if (req.url.path == '/api/items/esc-vis/option-image') {
          return http.Response.bytes(
            _tinyPngBytes,
            200,
            headers: {'content-type': 'image/png'},
          );
        }
        return http.Response(jsonEncode(stateJson), 200);
      });

      final store = _makeStoreWithMock(mock, stateJson);
      await tester.pumpWidget(_wrapApp(InboxScreen(store: store)));
      await tester.pumpAndSettle();

      expect(find.text('Visual options'), findsOneWidget);
      await tester.tap(find.byKey(const Key('inbox_expand_btn_esc-vis')));
      await tester.pumpAndSettle();

      expect(find.text('Fits 4 cards above the fold'), findsOneWidget);
      expect(find.text('Extra breathing room'), findsOneWidget);

      // Tap zoom icon to open fullscreen lightbox
      await tester.tap(find.byKey(const Key('visual_opt_zoom_esc-vis_0')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('image_lightbox_close')), findsOneWidget);

      await tester.tap(find.byKey(const Key('image_lightbox_close')));
      await tester.pumpAndSettle();
    });

    testWidgets('EscalationReviewScreen detects stale snapshot, switches to Sent, adds line-range annotation, and submits answer', (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      Map<String, dynamic>? submittedPayload;
      final stateJson = {
        'mode': 'hub',
        'items': [
          {
            'id': 'esc-diff',
            'station': 'review',
            'mission': {'repo_slug': 'app', 'id': 'm1', 'ticket': 'WBS-301'},
            'question': 'Approve auth middleware diff?',
            'options': ['Approve', 'Request changes'],
            'recommendation': 'Approve',
            'detail_path': '/files/auth.diff',
            'status': 'open',
            'machine_id': 'mac-1',
          },
        ],
      };

      final mock = MockClient((req) async {
        if (req.url.path == '/api/state') {
          return http.Response(jsonEncode(stateJson), 200);
        }
        if (req.url.path == '/api/items/esc-diff/detail' &&
            req.url.queryParameters['meta'] == '1') {
          return http.Response(
            jsonEncode({
              'filename': 'auth.diff',
              'kind': 'diff',
              'content_type': 'text/plain; charset=utf-8',
              'stale': true,
              'snapshot_available': true,
              'live_exists': true,
              'version': req.url.queryParameters['version'] ?? 'current',
            }),
            200,
          );
        }
        if (req.url.path == '/api/items/esc-diff/detail') {
          final ver = req.url.queryParameters['version'] ?? 'current';
          final text = ver == 'sent'
              ? '@@ -1,2 +1,3 @@\n+const sentLine = true;\n+return verify(req);'
              : '@@ -1,2 +1,3 @@\n+const currentLine = true;\n+return verify(req);';
          return http.Response(
            text,
            200,
            headers: {
              'content-type': 'text/plain; charset=utf-8',
              'x-detail-version': ver,
              'x-detail-filename': 'auth.diff',
            },
          );
        }
        if (req.url.path == '/api/items/esc-diff/answer') {
          submittedPayload = jsonDecode(req.body) as Map<String, dynamic>;
          return http.Response(jsonEncode({'ok': true}), 200);
        }
        return http.Response('not found', 404);
      });

      final store = _makeStoreWithMock(mock, stateJson);
      final item = store.state.items.single;

      await tester.pumpWidget(
        _wrapApp(EscalationReviewScreen(store: store, item: item)),
      );
      await tester.pumpAndSettle();

      // Stale banner visible + current version loaded
      expect(find.byKey(const Key('review_stale_banner')), findsOneWidget);
      expect(find.text('+const currentLine = true;'), findsOneWidget);

      // Switch to Sent snapshot
      await tester.tap(find.byKey(const Key('review_ver_sent')));
      await tester.pumpAndSettle();
      expect(find.text('+const sentLine = true;'), findsOneWidget);

      // Tap line 2 and line 3 to create a line-range annotation
      await tester.tap(find.byKey(const Key('code_line_auth.diff_2')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('code_line_auth.diff_3')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('review_line_composer')), findsOneWidget);

      await tester.enterText(
        find.byKey(const Key('review_line_ann_input')),
        'Handle missing header',
      );
      await tester.tap(find.byKey(const Key('review_line_ann_submit')));
      await tester.pumpAndSettle();

      // Switch to Decision tab on phone and submit
      expect(find.text('Decision (1)'), findsOneWidget);
      await tester.tap(find.byKey(const Key('review_go_decision_btn')));
      await tester.pumpAndSettle();

      expect(find.text('Draft annotations (1)'), findsOneWidget);
      expect(find.text('Handle missing header'), findsOneWidget);

      await tester.tap(find.byKey(const Key('review_answer_btn')));
      await tester.pumpAndSettle();

      expect(submittedPayload, isNotNull);
      expect(submittedPayload!['text'], 'Approve');
      final anns = submittedPayload!['annotations'] as List;
      expect(anns, hasLength(1));
      expect(anns.single['kind'], 'line');
      expect(anns.single['line_start'], 2);
      expect(anns.single['line_end'], 3);
      expect(anns.single['version'], 'sent');
      expect(anns.single['comment'], 'Handle missing header');
    });

    testWidgets('EscalationReviewScreen supports image pin annotations and wide 2-pane split layout', (tester) async {
      tester.view.physicalSize = const Size(1280, 800);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      Map<String, dynamic>? discussPayload;
      final stateJson = {
        'mode': 'hub',
        'items': [
          {
            'id': 'esc-img',
            'station': 'ui_review',
            'mission': {'repo_slug': 'app', 'id': 'm2', 'ticket': 'WBS-400'},
            'question': 'Verify screenshot alignment',
            'options': ['Looks good', 'Fix spacing'],
            'detail_path': '/files/preview.png',
            'status': 'open',
            'machine_id': 'mac-1',
          },
        ],
      };

      final mock = MockClient((req) async {
        if (req.url.path == '/api/state') {
          return http.Response(jsonEncode(stateJson), 200);
        }
        if (req.url.path == '/api/items/esc-img/detail' &&
            req.url.queryParameters['meta'] == '1') {
          return http.Response(
            jsonEncode({
              'filename': 'preview.png',
              'kind': 'image',
              'content_type': 'image/png',
              'stale': false,
              'snapshot_available': false,
              'live_exists': true,
              'version': 'current',
            }),
            200,
          );
        }
        if (req.url.path == '/api/items/esc-img/detail') {
          return http.Response.bytes(
            _tinyPngBytes,
            200,
            headers: {
              'content-type': 'image/png',
              'x-detail-filename': 'preview.png',
            },
          );
        }
        if (req.url.path == '/api/items/esc-img/discuss') {
          discussPayload = jsonDecode(req.body) as Map<String, dynamic>;
          return http.Response(jsonEncode({'ok': true}), 200);
        }
        return http.Response('not found', 404);
      });

      final store = _makeStoreWithMock(mock, stateJson);
      final item = store.state.items.single;

      await tester.pumpWidget(
        _wrapApp(EscalationReviewScreen(store: store, item: item)),
      );
      await tester.pumpAndSettle();

      // Wide 2-pane layout shows both stage and decision pane simultaneously
      expect(find.byKey(const Key('review_image_pin_stage')), findsOneWidget);
      expect(find.byKey(const Key('review_answer_btn')), findsOneWidget);
      expect(find.byKey(const Key('review_fullscreen_toggle')), findsOneWidget);

      // Tap center of image stage to drop a pin
      await tester.tap(find.byKey(const Key('review_image_pin_stage')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('review_pin_composer')), findsOneWidget);

      await tester.enterText(
        find.byKey(const Key('review_pin_ann_input')),
        'Button clipped on right',
      );
      await tester.tap(find.byKey(const Key('review_pin_ann_submit')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('image_pin_marker_1')), findsOneWidget);
      expect(find.text('Draft annotations (1)'), findsOneWidget);

      // Submit Discuss with the image pin attached (empty text auto-summarized)
      await tester.tap(find.byKey(const Key('review_discuss_btn')));
      await tester.pumpAndSettle();

      expect(discussPayload, isNotNull);
      final anns = discussPayload!['annotations'] as List;
      expect(anns, hasLength(1));
      expect(anns.single['kind'], 'image_pin');
      expect(anns.single['pin'], 1);
      expect(anns.single['comment'], 'Button clipped on right');

      // Fullscreen toggle hides decision pane
      await tester.tap(find.byKey(const Key('review_fullscreen_toggle')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('review_answer_btn')), findsNothing);
    });

    testWidgets('EscalationReviewScreen renders Guided Review coverage banner and toggles Raw mode', (tester) async {
      final stateJson = {
        'mode': 'hub',
        'items': [
          {
            'id': 'esc-gr',
            'station': 'review',
            'mission': {'repo_slug': 'app', 'id': 'm3', 'ticket': 'WBS-500'},
            'question': 'Review guided walkthrough?',
            'options': ['Approve'],
            'detail_path': '/files/guided_review.json',
            'status': 'open',
            'machine_id': 'mac-1',
          },
        ],
      };

      final mock = MockClient((req) async {
        if (req.url.path == '/api/items/esc-gr/detail' &&
            req.url.queryParameters['meta'] == '1') {
          return http.Response(
            jsonEncode({
              'filename': 'guided_review.json',
              'kind': 'guided_review',
              'content_type': 'application/json; charset=utf-8',
              'stale': false,
              'snapshot_available': false,
              'live_exists': true,
              'version': 'current',
            }),
            200,
          );
        }
        if (req.url.path == '/api/items/esc-gr/guided-review') {
          return http.Response(
            jsonEncode({
              'version': 'current',
              'diff_found': true,
              'review': {
                'schema': 'guided-review/v1',
                'title': 'Token Store Refactor',
                'summary': 'Moves tokens to atomic file writes.',
                'sections': [],
              },
              'coverage': {
                'total_diff_files': 1,
                'covered_files': ['lib/store.mjs'],
                'uncovered_files': [],
                'unknown_files': [],
                'verified': true,
                'sections': [
                  {
                    'id': 'sec-1',
                    'title': '1. Atomic writer',
                    'summary': 'Prevents partial writes',
                    'files': [
                      {
                        'path': 'lib/store.mjs',
                        'status': 'modified',
                        'in_diff': true,
                        'note': 'Uses temp file + rename',
                        'hunks_data': [
                          {
                            'header': '@@ -5,2 +5,3 @@',
                            'lines': [' const p = path;', '+await rename(tmp, p);'],
                          },
                        ],
                      },
                    ],
                  },
                ],
                'uncovered_diffs': [],
              },
            }),
            200,
          );
        }
        if (req.url.path == '/api/items/esc-gr/detail') {
          return http.Response(
            '{"schema":"guided-review/v1"}',
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        return http.Response('not found', 404);
      });

      final store = _makeStoreWithMock(mock, stateJson);
      await tester.pumpWidget(
        _wrapApp(EscalationReviewScreen(store: store, item: store.state.items.single)),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('guided_review_coverage_banner')), findsOneWidget);
      expect(find.text('Verified · 1/1 diff files covered'), findsOneWidget);
      expect(find.text('1. Atomic writer'), findsOneWidget);
      expect(find.text('+await rename(tmp, p);'), findsOneWidget);

      // Switch to Raw mode
      await tester.tap(find.byKey(const Key('review_mode_raw')));
      await tester.pumpAndSettle();
      expect(find.text('{"schema":"guided-review/v1"}'), findsOneWidget);
    });
  });
}
