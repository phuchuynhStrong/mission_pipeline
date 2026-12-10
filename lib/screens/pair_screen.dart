import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../state/demo_fleet_data.dart';
import '../state/fleet_store.dart';
import '../theme/fleet_theme.dart';
import '../widgets/linear_primitives.dart';

enum _PairMethod { pairingCode, directToken }

/// Linear/Raycast-inspired minimal onboarding & pairing screen.
class PairScreen extends StatefulWidget {
  const PairScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<PairScreen> createState() => _PairScreenState();
}

class _PairScreenState extends State<PairScreen> {
  final _formKey = GlobalKey<FormState>();
  final _hubUrlController = TextEditingController();
  final _codeController = TextEditingController();
  final _deviceNameController = TextEditingController(text: 'Fleet Mobile');
  final _tokenController = TextEditingController();

  _PairMethod _method = _PairMethod.pairingCode;
  bool _obscureToken = true;

  @override
  void dispose() {
    _hubUrlController.dispose();
    _codeController.dispose();
    _deviceNameController.dispose();
    _tokenController.dispose();
    super.dispose();
  }

  String _platformName() {
    switch (defaultTargetPlatform) {
      case TargetPlatform.iOS:
        return 'ios';
      case TargetPlatform.android:
        return 'android';
      case TargetPlatform.macOS:
        return 'macos';
      default:
        return 'mobile';
    }
  }

  Future<void> _pasteInto(TextEditingController controller) async {
    final data = await Clipboard.getData(Clipboard.kTextPlain);
    final text = data?.text?.trim();
    if (text != null && text.isNotEmpty) {
      HapticFeedback.selectionClick();
      controller.text = text;
    }
  }

  Future<void> _submit() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    HapticFeedback.lightImpact();
    final url = _hubUrlController.text.trim();
    try {
      if (_method == _PairMethod.pairingCode) {
        await widget.store.pairWithCode(
          hubUrl: url,
          code: _codeController.text.trim(),
          deviceName: _deviceNameController.text.trim(),
          platform: _platformName(),
        );
      } else {
        await widget.store.connectDirect(
          hubUrl: url,
          token: _tokenController.text.trim(),
        );
      }
    } catch (_) {
      // Rendered inline via store.error.
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final store = widget.store;
        final p = FleetPalette.of(context);
        return Scaffold(
          body: SafeArea(
            child: Center(
              child: SingleChildScrollView(
                padding: const EdgeInsets.symmetric(
                  horizontal: 24,
                  vertical: 32,
                ),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 400),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      // Minimal monochrome mark
                      Center(
                        child: Container(
                          width: 48,
                          height: 48,
                          decoration: BoxDecoration(
                            color: p.surfaceRaised,
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: p.border),
                          ),
                          child: Icon(
                            Icons.hub_outlined,
                            size: 24,
                            color: p.textPrimary,
                          ),
                        ),
                      ),
                      const SizedBox(height: 20),
                      Text(
                        'Fleet Hub Mobile',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.headlineSmall,
                      ),
                      const SizedBox(height: 8),
                      Text(
                        'Connect to your Cloud Fleet Hub to triage escalations and orchestrate your Macs.',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                          fontSize: 13.5,
                          height: 1.45,
                          color: p.textSecondary,
                        ),
                      ),
                      const SizedBox(height: 28),
                      LinearSegmentedControl<_PairMethod>(
                        value: _method,
                        options: const [
                          (value: _PairMethod.pairingCode, label: 'Pairing Code'),
                          (value: _PairMethod.directToken, label: 'Direct Token'),
                        ],
                        onChanged: store.loading
                            ? null
                            : (next) {
                                store.clearError();
                                setState(() => _method = next);
                              },
                      ),
                      const SizedBox(height: 24),
                      Form(
                        key: _formKey,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            LinearLabeledField(
                              label: 'Hub URL',
                              child: TextFormField(
                                key: const Key('pair_hub_url_field'),
                                controller: _hubUrlController,
                                keyboardType: TextInputType.url,
                                textInputAction: TextInputAction.next,
                                autocorrect: false,
                                style: TextStyle(
                                  fontSize: 14,
                                  color: p.textPrimary,
                                ),
                                decoration: const InputDecoration(
                                  hintText: 'https://hub.example.com',
                                ),
                                validator: (value) {
                                  final v = value?.trim() ?? '';
                                  if (v.isEmpty) return 'Enter your Hub URL';
                                  final uri = Uri.tryParse(v);
                                  if (uri == null ||
                                      !(uri.isScheme('http') ||
                                          uri.isScheme('https')) ||
                                      uri.host.isEmpty) {
                                    return 'Enter a valid http:// or https:// URL';
                                  }
                                  return null;
                                },
                              ),
                            ),
                            const SizedBox(height: 16),
                            if (_method == _PairMethod.pairingCode) ...[
                              LinearLabeledField(
                                label: 'Pairing Code',
                                child: TextFormField(
                                  key: const Key('pair_code_field'),
                                  controller: _codeController,
                                  autocorrect: false,
                                  textInputAction: TextInputAction.next,
                                  textCapitalization:
                                      TextCapitalization.characters,
                                  style: TextStyle(
                                    fontSize: 14,
                                    fontFamily: 'monospace',
                                    letterSpacing: 1.2,
                                    color: p.textPrimary,
                                  ),
                                  decoration: InputDecoration(
                                    hintText: 'ABCD1234',
                                    suffixIcon: IconButton(
                                      tooltip: 'Paste code',
                                      onPressed: () =>
                                          _pasteInto(_codeController),
                                      icon: Icon(
                                        Icons.content_paste_rounded,
                                        size: 16,
                                        color: p.textTertiary,
                                      ),
                                    ),
                                  ),
                                  validator: (value) {
                                    final v = value?.trim() ?? '';
                                    if (v.length < 4) {
                                      return 'Enter the 8-char pairing code';
                                    }
                                    return null;
                                  },
                                ),
                              ),
                              const SizedBox(height: 16),
                              LinearLabeledField(
                                label: 'Device Name',
                                child: TextFormField(
                                  key: const Key('pair_device_name_field'),
                                  controller: _deviceNameController,
                                  textInputAction: TextInputAction.done,
                                  onFieldSubmitted: (_) => _submit(),
                                  style: TextStyle(
                                    fontSize: 14,
                                    color: p.textPrimary,
                                  ),
                                  decoration: const InputDecoration(
                                    hintText: "Phuc's iPhone",
                                  ),
                                ),
                              ),
                            ] else ...[
                              LinearLabeledField(
                                label: 'HUB_TOKEN',
                                child: TextFormField(
                                  key: const Key('pair_token_field'),
                                  controller: _tokenController,
                                  obscureText: _obscureToken,
                                  autocorrect: false,
                                  textInputAction: TextInputAction.done,
                                  onFieldSubmitted: (_) => _submit(),
                                  style: TextStyle(
                                    fontSize: 14,
                                    fontFamily: 'monospace',
                                    color: p.textPrimary,
                                  ),
                                  decoration: InputDecoration(
                                    hintText: '32-char hex token',
                                    suffixIcon: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        IconButton(
                                          tooltip: 'Paste token',
                                          onPressed: () =>
                                              _pasteInto(_tokenController),
                                          icon: Icon(
                                            Icons.content_paste_rounded,
                                            size: 16,
                                            color: p.textTertiary,
                                          ),
                                        ),
                                        IconButton(
                                          tooltip: _obscureToken
                                              ? 'Show token'
                                              : 'Hide token',
                                          onPressed: () => setState(
                                            () => _obscureToken = !_obscureToken,
                                          ),
                                          icon: Icon(
                                            _obscureToken
                                                ? Icons.visibility_outlined
                                                : Icons.visibility_off_outlined,
                                            size: 16,
                                            color: p.textTertiary,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                  validator: (value) {
                                    final v = value?.trim() ?? '';
                                    if (v.isEmpty) {
                                      return 'Enter your HUB_TOKEN';
                                    }
                                    return null;
                                  },
                                ),
                              ),
                            ],
                            if (store.error != null) ...[
                              const SizedBox(height: 16),
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 12,
                                  vertical: 10,
                                ),
                                decoration: BoxDecoration(
                                  color: p.signalRed.withValues(alpha: 0.10),
                                  borderRadius:
                                      BorderRadius.circular(FleetTheme.radiusSm),
                                  border: Border.all(
                                    color: p.signalRed.withValues(alpha: 0.30),
                                  ),
                                ),
                                child: Text(
                                  store.error!,
                                  style: TextStyle(
                                    color: p.signalRed,
                                    fontSize: 12.5,
                                  ),
                                ),
                              ),
                            ],
                            const SizedBox(height: 22),
                            LinearButton(
                              key: const Key('pair_submit_button'),
                              label: _method == _PairMethod.pairingCode
                                  ? 'Pair Device'
                                  : 'Connect',
                              loading: store.loading,
                              expand: true,
                              onPressed: store.loading ? null : _submit,
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 18),
                      Center(
                        child: LinearButton(
                          key: const Key('pair_demo_button'),
                          label: 'Explore Demo Fleet',
                          variant: LinearButtonVariant.ghost,
                          compact: true,
                          onPressed: store.loading
                              ? null
                              : () {
                                  HapticFeedback.selectionClick();
                                  DemoFleetHub.activateDemoOn(store);
                                },
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
