import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('Early choices', () {
    final item = EscalationItem.fromJson({
      'id': 'i1',
      'station': 'early_choices',
      'question': '2 choices',
      'status': 'open',
      'options': ['Keep the marked answers'],
      'choices': [
        {
          'id': 'A2',
          'topic': 'Buttons on the page',
          'marked': 'Add to a More menu',
          'others': ['Leave out'],
          'why': 'the panel has them',
        },
        {'id': 'A5', 'topic': 'Summary', 'marked': 'Above', 'others': null},
        {'id': '', 'marked': 'bad'},
        'bad',
      ],
    });

    test('parses choices and skips bad rows', () {
      expect(item.choices.map((c) => c.id), ['A2', 'A5']);
      expect(item.choices.first.answers, ['Add to a More menu', 'Leave out']);
      expect(item.choices.last.answers, ['Above']);
      expect(EscalationItem.fromJson({'id': 'x'}).choices, isEmpty);
    });

    test('answer text names only what differs from the marked answers', () {
      expect(earlyChoicesAnswer(item.choices, {}), 'Keep the marked answers');
      expect(
        earlyChoicesAnswer(item.choices, {'A2': 'Add to a More menu'}),
        'Keep the marked answers',
      );
      expect(
        earlyChoicesAnswer(item.choices, {
          'A2': 'Leave out',
          'A5': 'Above',
        }, ownWords: ' as the web does '),
        'A2: Leave out\nas the web does',
      );
    });
  });

  group('FleetState.fromJson', () {
    test('parses complete Hub /api/state payload accurately', () {
      final state = FleetState.fromJson({
        'mode': 'hub',
        'generated': '2026-12-10T21:00:00Z',
        'machines': [
          {
            'id': 'mac-1',
            'name': 'MacBook Pro',
            'hostname': 'mbp.local',
            'platform': 'darwin',
            'status': 'online',
            'status_hint': 'online',
            'last_seen': '2026-12-10T20:59:55Z',
            'last_seen_age_sec': 5,
            'max_missions': 4,
            'active_missions': 2,
            'open_escalations': 1,
            'repos': [
              {'name': 'app', 'path': '/Users/phuc/app'},
            ],
          },
          {
            'id': 'mac-2',
            'name': 'Mac Studio',
            'status': 'draining',
            'active_missions': 1,
          },
        ],
        'missions': [
          {
            'repo_slug': 'app',
            'id': 'm1',
            'ticket': 'WBS-15469',
            'title': 'Auth refactor',
            'stage': 'review',
            'status': 'waiting_user',
            'waiting': true,
            'attention': 'Approve approach',
            'pr': {'number': 42, 'url': 'https://github.com/org/app/pull/42'},
            'stages_order': ['plan', 'build', 'review'],
            'stages_summary': {
              'plan': {'status': 'done'},
              'build': {'status': 'done'},
              'review': {'status': 'waiting_user', 'rounds': 2},
            },
            'terminal': false,
            'autopilot': true,
            'machine_id': 'mac-1',
            'machine_name': 'MacBook Pro',
            'machine_status': 'online',
          },
        ],
        'epics': [
          {
            'repo_slug': 'app',
            'id': 'e1',
            'ticket': 'WBS-100',
            'title': 'Q4 Auth Epic',
            'stage': 'build',
            'missions': ['m1', 'm2'],
            'machine_id': 'mac-1',
            'machine_name': 'MacBook Pro',
          },
        ],
        'items': [
          {
            'id': 'item-1',
            'station': 'review',
            'mission': {
              'repo_slug': 'app',
              'id': 'm1',
              'ticket': 'WBS-15469',
              'title': 'Auth refactor',
            },
            'question': 'Approve approach for auth refactor?',
            'options': ['Approve', 'Request changes'],
            'recommendation': 'Approve',
            'detail_path': '/tmp/detail.html',
            'status': 'open',
            'machine_id': 'mac-1',
            'machine_name': 'MacBook Pro',
            'machine_status': 'online',
          },
        ],
        'queue': [
          {
            'id': 'q_1',
            'ticket': 'WBS-999',
            'repo': '/Users/phuc/app',
            'status': 'queued',
            'autopilot': true,
            'mode': 'plan',
            'priority': 10,
          },
        ],
        'scheduler': {
          'enabled': true,
          'policy': 'round_robin',
          'default_max_missions': 5,
          'preferred_machine_id': 'mac-1',
        },
        'coordinator': {
          'status': 'live',
          'online_machines': 2,
          'total_machines': 2,
          'active_workers': 3,
        },
      });

      expect(state.mode, 'hub');
      expect(state.machines, hasLength(2));
      expect(state.machines.first.isOnline, isTrue);
      expect(state.machines.first.repos.single.name, 'app');
      expect(state.machines[1].isDraining, isTrue);

      expect(state.missions.single.ticket, 'WBS-15469');
      expect(state.missions.single.prNumber, 42);
      expect(state.missions.single.autopilot, isTrue);
      expect(state.missions.single.waiting, isTrue);
      expect(state.missions.single.stagesSummary['review']?.rounds, 2);

      expect(state.epics.single.missionsCount, 2);
      expect(state.openEscalationCount, 1);
      expect(state.items.single.options, ['Approve', 'Request changes']);
      expect(state.items.single.recommendation, 'Approve');
      expect(state.items.single.hasDetail, isTrue);

      expect(state.queue.single.displayLabel, 'WBS-999');
      expect(state.scheduler.enabled, isTrue);
      expect(state.scheduler.policy, 'round_robin');
      expect(state.coordinator.onlineMachines, 2);
    });

    test('defensively handles empty, null, and wrong-typed JSON fields', () {
      final state = FleetState.fromJson({
        'mode': null,
        'machines': 'not-a-list',
        'missions': [
          {'id': 123, 'waiting': 'true', 'autopilot': 1, 'pr': 'invalid'},
        ],
        'items': [
          {'id': null, 'options': 'bad', 'mission': null},
        ],
        'scheduler': {'policy': 'unknown_policy', 'enabled': 'false'},
      });

      expect(state.mode, 'hub');
      expect(state.machines, isEmpty);
      expect(state.missions.single.id, '123');
      expect(state.missions.single.waiting, isTrue);
      expect(state.missions.single.autopilot, isTrue);
      expect(state.items.single.options, isEmpty);
      expect(state.scheduler.policy, 'least_loaded');
      expect(state.scheduler.enabled, isFalse);
    });
  });

  group('MissionDetail.fromJson', () {
    test('parses timeline bars, bands, ticks, and artifacts', () {
      final detail = MissionDetail.fromJson({
        'mission': {'repo_slug': 'app', 'id': 'm1', 'stage': 'build'},
        'events': [
          {'at': '2026-12-10T20:00:00Z', 'text': 'Started build'},
        ],
        'artifacts': [
          {
            'label': 'QA handoff',
            'kind': 'path',
            'value': '/files/qa-handoff.html',
            'previewable': true,
            'format': 'html',
          },
          {
            'label': 'mission brief',
            'kind': 'path',
            'value': '/files/mission.md',
            'previewable': true,
            'format': 'text',
          },
        ],
        'timeline': {
          'height': 240,
          'columns': [
            {'role': 'planner', 'slots': 1},
            {'role': 'build', 'slots': 2},
          ],
          'bars': [
            {
              'role': 'build',
              'slot': 0,
              'name': 'impl-1',
              'y1': 20,
              'y2': 110,
              'open': true,
              'duration': '12 m',
            },
          ],
          'bands': [
            {
              'kind': 'wait',
              'y1': 110,
              'y2': 146,
              'label': 'waiting for you · 25 m',
            },
          ],
          'ticks': [
            {'y': 8, 'label': '20:00'},
          ],
        },
        'git': {'branch': 'feat/auth', 'base_branch': 'main'},
      });

      expect(detail.artifacts, hasLength(2));
      expect(detail.artifacts[0].isHtml, isTrue);
      expect(detail.artifacts[0].index, 0);
      expect(detail.artifacts[1].isHtml, isFalse);
      expect(detail.artifacts[1].index, 1);
      expect(detail.timeline.height, 240);
      expect(detail.timeline.columns, hasLength(2));
      expect(detail.timeline.bars.single.role, 'build');
      expect(detail.timeline.bars.single.open, isTrue);
      expect(detail.timeline.bands.single.kind, 'wait');
      expect(detail.timeline.ticks.single.label, '20:00');
      expect(detail.git.branch, 'feat/auth');
    });

    test('LinearListResult and LinearIssueDetail parse nested Linear payloads', () {
      final list = LinearListResult.fromJson({
        'issues': [
          {
            'id': 'uuid-1',
            'identifier': 'WBS-15469',
            'title': 'Relay Linear queries through Mac Bridge',
            'state': {'name': 'In Progress', 'type': 'started'},
            'priority': 2,
            'assignee': {'name': 'Phuc'},
            'team': {'key': 'WBS', 'name': 'Core'},
            'labels': [
              {'name': 'hub'},
              'mobile',
            ],
          },
        ],
        'truncated': true,
      });

      expect(list.truncated, isTrue);
      expect(list.issues, hasLength(1));
      final issue = list.issues.single;
      expect(issue.displayKey, 'WBS-15469');
      expect(issue.stateName, 'In Progress');
      expect(issue.stateType, 'started');
      expect(issue.priorityLabel, 'High');
      expect(issue.assigneeName, 'Phuc');
      expect(issue.teamKey, 'WBS');
      expect(issue.labels, ['hub', 'mobile']);

      final detail = LinearIssueDetail.fromJson({
        'issue': {
          'id': 'uuid-1',
          'identifier': 'WBS-15469',
          'title': 'Relay Linear queries',
          'description': 'Full ticket body',
        },
        'comments': [
          {
            'id': 'c1',
            'body': 'Looks good',
            'user': {'name': 'Alice'},
          },
        ],
        'children': [
          {'id': 'uuid-2', 'identifier': 'WBS-15470', 'title': 'Subtask'},
        ],
        'relations': [
          {
            'id': 'r1',
            'type': 'blocks',
            'relatedIssue': {'identifier': 'WBS-15471', 'title': 'Downstream'},
          },
        ],
        'attachments': [
          {'id': 'a1', 'title': 'PR #418', 'url': 'https://github.com/org/repo/pull/418'},
        ],
      });

      expect(detail.issue.description, 'Full ticket body');
      expect(detail.comments.single.authorName, 'Alice');
      expect(detail.children.single.displayKey, 'WBS-15470');
      expect(detail.relations.single.relatedIdentifier, 'WBS-15471');
      expect(detail.attachments.single.title, 'PR #418');
    });

    test('HealthData parses summary and computes Precheck A/B fallback from lines', () {
      final health = HealthData.fromJson({
        'lines': [
          {
            'id': 'l1',
            'mission': {'ticket': 'WBS-1', 'title': 'Fix bug'},
            'precheck_gate': 'GREEN',
            'precheck_method': 'autogate',
            'precheck': {
              'surface': 'field',
              'kind': 'bug',
              'duration_sec': 300,
              'bugs_found': 1,
              'expecteds_covered_pct': 90,
            },
          },
          {
            'id': 'l2',
            'mission': {'ticket': 'WBS-2', 'title': 'Add feature'},
            'precheck_gate': 'RED',
            'precheck_method': 'wb-ai-check',
            'precheck': {
              'surface': 'web',
              'kind': 'feature',
              'duration_sec': 600,
              'bugs_found': 3,
              'ui_defects_found': 2,
              'expecteds_covered_pct': 95,
            },
          },
        ],
        'summary': {
          'n': 2,
          'total': 2,
          'enough': false,
          'window_days': 30,
          'strip': [
            {
              'key': 'first_pass',
              'label': 'First-pass yield',
              'value': 80,
              'unit': '%',
              'detail': '4 of 5',
              'series': [1, 1, 0, 1],
            },
          ],
          'failures': [],
        },
        'evals': [
          {
            'name': 'gate-eval',
            'runs': [
              {'run': '2026-12-14', 'passed': 19, 'total': 20, 'pct': 95},
            ],
          },
        ],
      });

      expect(health.lines, hasLength(2));
      expect(health.summary.strip.single.formattedValue, '80%');
      expect(health.evals.single.latest?.pct, 95);
      expect(health.precheckAb.hasData, isTrue);
      expect(health.precheckAb.methods.autogate.runs, 1);
      expect(health.precheckAb.methods.autogate.greenRate, 100);
      expect(health.precheckAb.methods.wbAiCheck.runs, 1);
      expect(health.precheckAb.methods.wbAiCheck.bugsFound, 3);
      expect(health.precheckAb.forFilter('field', 'bug').autogate.runs, 1);
      expect(health.precheckAb.forFilter('field', 'bug').wbAiCheck.runs, 0);
    });
  });

  group('EscalationItem structured options', () {
    test('parses mixed string and object options safely without crashing', () {
      final item = EscalationItem.fromJson({
        'id': 'item-visual-1',
        'station': 'ui_review',
        'question': 'Pick the card layout',
        'status': 'open',
        'options': [
          'Keep current',
          {
            'label': 'Compact grid',
            'image_path': '/tmp/compact.png',
            'caption': '2-column layout',
          },
          {'label': ''}, // ignored
          null, // ignored
        ],
      });

      expect(item.options, ['Keep current', 'Compact grid']);
      expect(item.structuredOptions, hasLength(2));
      expect(item.structuredOptions[0].label, 'Keep current');
      expect(item.structuredOptions[0].hasImage, isFalse);
      expect(item.structuredOptions[1].label, 'Compact grid');
      expect(item.structuredOptions[1].imagePath, '/tmp/compact.png');
      expect(item.structuredOptions[1].caption, '2-column layout');
      expect(item.structuredOptions[1].hasImage, isTrue);
    });
  });

  group('EpicDetail.fromJson', () {
    test('parses children, merged progress, waves, order waits, and artifacts', () {
      final detail = EpicDetail.fromJson({
        'epic': {
          'repo_slug': 'mission_pipeline',
          'id': 'ep-1',
          'ticket': 'EPIC-42',
          'title': 'Cloud Fleet Hub',
          'status': 'building',
          'merged': 1,
          'waits': 1,
          'autopilot': true,
          'terminal': false,
          'children': [
            {
              'id': 'm1',
              'ticket': 'WBS-101',
              'title': 'Base sync',
              'stage': 'done',
              'merged': true,
              'waits_for': [],
              'waiting': false,
              'terminal': true,
            },
            {
              'id': 'm2',
              'ticket': 'WBS-102',
              'title': 'Auth layer',
              'stage': 'queue',
              'merged': false,
              'waits_for': ['m1'],
              'waiting': false,
              'terminal': false,
            },
          ],
          'machine_id': 'mac-1',
          'machine_name': 'Mac Studio',
        },
        'events': [
          {'at': '16:10', 'text': 'Epic created'},
        ],
        'order': {
          'ready': true,
          'waits': [
            {'from': 'm2', 'to': 'm1', 'why': 'Needs base sync'},
          ],
        },
        'waves': {'m1': 1, 'm2': 2},
        'artifacts': [
          {
            'label': 'order page',
            'kind': 'path',
            'value': '/files/mission_pipeline/ep-1/order.html',
            'previewable': true,
            'format': 'html',
          },
        ],
      });

      expect(detail.epic.id, 'ep-1');
      expect(detail.epic.ticket, 'EPIC-42');
      expect(detail.epic.totalChildren, 2);
      expect(detail.epic.merged, 1);
      expect(detail.epic.waits, 1);
      expect(detail.epic.autopilot, isTrue);
      expect(detail.epic.progressRatio, 0.5);
      expect(detail.epic.children, hasLength(2));
      expect(detail.epic.children.last.waitsFor, ['m1']);
      expect(detail.order.ready, isTrue);
      expect(detail.order.waits.single.why, 'Needs base sync');
      expect(detail.waves['m1'], 1);
      expect(detail.waves['m2'], 2);
      expect(detail.artifacts.single.isHtml, isTrue);
      expect(detail.events.single.text, 'Epic created');
    });
  });

  group('MissionSummary multi-ticket bundle', () {
    test('parses tickets, dropped_tickets, isBundle, and ticketLabel', () {
      final m = MissionSummary.fromJson({
        'repo_slug': 'APP',
        'id': 'job-detail-fixes',
        'ticket': 'WBS-101',
        'tickets': ['WBS-101', 'WBS-102', 'WBS-103'],
        'dropped_tickets': [
          {
            'ticket': 'WBS-104',
            'at': '2026-12-15T10:00:00Z',
            'reason': 'unclear at validate',
          },
        ],
        'title': 'Job detail fixes',
        'stage': 'build',
      });
      expect(m.isBundle, isTrue);
      expect(m.tickets, ['WBS-101', 'WBS-102', 'WBS-103']);
      expect(m.ticketLabel, 'WBS-101+2');
      expect(m.droppedTickets, hasLength(1));
      expect(m.droppedTickets.single.ticket, 'WBS-104');
      expect(m.droppedTickets.single.reason, 'unclear at validate');
    });
  });

  group('Missionless EscalationItem and CoordinatorChatState', () {
    test('parses missionless EscalationItem with title', () {
      final item = EscalationItem.fromJson({
        'id': '20261219-coordinator-coordinator-ab12',
        'station': 'coordinator',
        'mission': null,
        'title': 'Missing repo',
        'question': 'Which repo?',
        'status': 'open',
      });
      expect(item.isMissionless, isTrue);
      expect(item.title, 'Missing repo');
      expect(item.missionId, isNull);
    });

    test('parses FleetState.coordinatorChat', () {
      final state = FleetState.fromJson({
        'mode': 'hub',
        'coordinator_chat': {
          'updated': '2026-12-19T12:00:00Z',
          'discussing': true,
          'thread': [
            {'id': 'cc-1', 'role': 'user', 'text': 'Hello', 'status': 'sent'},
            {'id': 'cc-2', 'role': 'agent', 'text': 'Hi there'},
          ],
        },
      });
      expect(state.coordinatorChat.discussing, isTrue);
      expect(state.coordinatorChat.thread, hasLength(2));
      expect(state.coordinatorChat.thread.first.isUser, isTrue);
      expect(state.coordinatorChat.thread.last.isUser, isFalse);
      expect(state.coordinatorChat.thread.last.text, 'Hi there');
    });
  });

  group('AwaitingCommandInfo parsing', () {
    test('parses awaiting_command from MissionSummary json', () {
      final m = MissionSummary.fromJson({
        'repo_slug': 'APP',
        'id': 'm-ready',
        'ticket': 'WBS-201',
        'title': 'Ready PR',
        'stage': 'ready',
        'pr': {'number': 44, 'url': 'https://github.com/org/repo/pull/44'},
        'awaiting_command': {
          'kind': 'merge',
          'label': 'Ready to merge',
          'can_merge': true,
          'reason': 'ready: risk Low; merge when you like',
        },
      });
      expect(m.hasAwaitingCommandField, isTrue);
      expect(m.awaitingCommand, isNotNull);
      expect(m.awaitingCommand!.kind, 'merge');
      expect(m.awaitingCommand!.label, 'Ready to merge');
      expect(m.awaitingCommand!.canMerge, isTrue);
      expect(m.awaitingCommand!.isMergeReady, isTrue);
      expect(m.awaitingCommand!.reason, 'ready: risk Low; merge when you like');

      final nullField = MissionSummary.fromJson({
        'repo_slug': 'APP',
        'id': 'm-running',
        'stage': 'ready',
        'awaiting_command': null,
      });
      expect(nullField.hasAwaitingCommandField, isTrue);
      expect(nullField.awaitingCommand, isNull);
    });
  });
}
