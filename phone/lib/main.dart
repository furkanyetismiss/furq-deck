import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:wakelock_plus/wakelock_plus.dart';
import 'package:webview_flutter/webview_flutter.dart';

const _kHost = 'host';
const _kCode = 'code';
const _defaultPort = 8765;
const _discoveryPort = 8766;
const _bg = Color(0xFF05070A);
const _card = Color(0xFF0D1118);
const _muted = Color(0xFF8495A8);
const _accent = Color(0xFF40E0D0);
const _onAccent = Color(0xFF071616);
const _danger = Color(0xFFEF233C);
const _permissions = MethodChannel('furqdeck/permissions');

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await SystemChrome.setPreferredOrientations(
    [DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight],
  );
  await SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
  await WakelockPlus.enable();
  await requestLocalNetwork();
  final prefs = await SharedPreferences.getInstance();
  runApp(FurqDeckApp(prefs: prefs));
}

/// Android 16+ needs ACCESS_LOCAL_NETWORK to reach the PC; false means "ask
/// again later", never a hard stop (older Androids simply don't have it).
Future<bool> requestLocalNetwork() async {
  try {
    return await _permissions.invokeMethod<bool>('requestLocalNetwork') ?? false;
  } on PlatformException {
    return false;
  } on MissingPluginException {
    return false;
  }
}

/// Normalizes "192.168.1.5" or "192.168.1.5:8765" into "host:port".
/// Returns null when the input is not a plain host[:port].
String? normalizeHost(String input) {
  final text = input
      .trim()
      .replaceFirst(RegExp(r'^https?://'), '')
      .replaceAll(RegExp(r'/+$'), '');
  final match = RegExp(r'^([a-zA-Z0-9.-]+)(?::(\d{1,5}))?$').firstMatch(text);
  if (match == null) return null;
  final port = int.tryParse(match.group(2) ?? '$_defaultPort');
  if (port == null || port < 1 || port > 65535) return null;
  return '${match.group(1)}:$port';
}

bool isValidCode(String code) => RegExp(r'^\d{6}$').hasMatch(code.trim());

/// A PC that answered the LAN discovery probe.
class FoundPc {
  const FoundPc(this.name, this.host);
  final String name;
  final String host;
}

/// Parses one discovery reply; null for anything that isn't a Furq! deck PC.
FoundPc? parseDiscoveryReply(String payload, String address) {
  try {
    final data = jsonDecode(payload);
    if (data is! Map || data['app'] != 'pcdeck') return null;
    final port = data['port'];
    if (port is! int || port < 1 || port > 65535) return null;
    final rawName = data['name'];
    final name = rawName is String && rawName.isNotEmpty ? rawName : address;
    return FoundPc(name, '$address:$port');
  } on FormatException {
    return null;
  }
}

/// Broadcasts "PCDECK?" and collects replies for [listenFor].
Future<List<FoundPc>> discoverPcs({
  Duration listenFor = const Duration(milliseconds: 1800),
}) async {
  final found = <String, FoundPc>{};
  RawDatagramSocket? socket;
  try {
    socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    socket.broadcastEnabled = true;
    final s = socket;
    s.listen((event) {
      if (event != RawSocketEvent.read) return;
      final datagram = s.receive();
      if (datagram == null) return;
      final pc = parseDiscoveryReply(
        utf8.decode(datagram.data, allowMalformed: true),
        datagram.address.address,
      );
      if (pc != null) found[pc.host] = pc;
    });
    final probe = utf8.encode('PCDECK?');
    for (var i = 0; i < 3; i++) {
      s.send(probe, InternetAddress('255.255.255.255'), _discoveryPort);
      await Future<void>.delayed(const Duration(milliseconds: 250));
    }
    await Future<void>.delayed(listenFor);
  } on SocketException {
    // no network / blocked broadcast: the manual address field still works
  } finally {
    socket?.close();
  }
  return found.values.toList();
}

class FurqDeckApp extends StatelessWidget {
  const FurqDeckApp({super.key, required this.prefs});

  final SharedPreferences prefs;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Furq! deck',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        brightness: Brightness.dark,
        scaffoldBackgroundColor: _bg,
        colorScheme: ColorScheme.fromSeed(
          seedColor: _accent,
          brightness: Brightness.dark,
          primary: _accent,
          onPrimary: _onAccent,
        ),
      ),
      home: Root(prefs: prefs),
    );
  }
}

class Root extends StatefulWidget {
  const Root({super.key, required this.prefs});

  final SharedPreferences prefs;

  @override
  State<Root> createState() => _RootState();
}

class _RootState extends State<Root> {
  String? _host;
  String? _code;

  @override
  void initState() {
    super.initState();
    _host = widget.prefs.getString(_kHost);
    _code = widget.prefs.getString(_kCode);
  }

  Future<void> _save(String host, String code) async {
    await widget.prefs.setString(_kHost, host);
    await widget.prefs.setString(_kCode, code);
    if (!mounted) return;
    setState(() {
      _host = host;
      _code = code;
    });
  }

  void _openSettings() => setState(() => _code = null);

  @override
  Widget build(BuildContext context) {
    final host = _host;
    final code = _code;
    if (host == null || code == null) {
      return SetupScreen(initialHost: _host, onSave: _save);
    }
    return DeckScreen(host: host, code: code, onSettings: _openSettings);
  }
}

class SetupScreen extends StatefulWidget {
  const SetupScreen({super.key, this.initialHost, required this.onSave});

  final String? initialHost;
  final Future<void> Function(String host, String code) onSave;

  @override
  State<SetupScreen> createState() => _SetupScreenState();
}

class _SetupScreenState extends State<SetupScreen> {
  late final TextEditingController _host =
      TextEditingController(text: widget.initialHost ?? '');
  final TextEditingController _code = TextEditingController();
  List<FoundPc> _found = const [];
  bool _searching = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    unawaited(_search());
  }

  @override
  void dispose() {
    _host.dispose();
    _code.dispose();
    super.dispose();
  }

  Future<void> _search() async {
    setState(() => _searching = true);
    final found = await discoverPcs();
    if (!mounted) return;
    setState(() {
      _found = found;
      _searching = false;
      if (found.length == 1 && _host.text.isEmpty) _host.text = found.first.host;
    });
  }

  Future<void> _submit() async {
    final host = normalizeHost(_host.text);
    if (host == null) {
      setState(() => _error = 'Bir bilgisayar seç ya da adresi yaz (ör. 192.168.1.105)');
      return;
    }
    if (!isValidCode(_code.text)) {
      setState(() => _error = 'Kod 6 haneli olmalı');
      return;
    }
    await widget.onSave(host, _code.text.trim());
  }

  Widget _pcList() {
    if (_searching) {
      return const Padding(
        padding: EdgeInsets.all(16),
        child: Row(children: [
          SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
          SizedBox(width: 12),
          Text('Ağdaki bilgisayarlar aranıyor…', style: TextStyle(color: _muted)),
        ]),
      );
    }
    if (_found.isEmpty) {
      return const Padding(
        padding: EdgeInsets.all(12),
        child: Text(
          "Bilgisayar bulunamadı. PC'de Furq! deck açık mı, telefon aynı Wi-Fi'de mi? "
          'Adresi sağdan elle de yazabilirsin.',
          style: TextStyle(color: _muted),
        ),
      );
    }
    return Column(
      children: [
        for (final pc in _found)
          Card(
            color: _host.text == pc.host ? _accent.withValues(alpha: 0.18) : _card,
            child: ListTile(
              leading: const Icon(Icons.computer, color: _accent),
              title: Text(pc.name),
              subtitle: Text(pc.host, style: const TextStyle(color: _muted)),
              onTap: () => setState(() => _host.text = pc.host),
            ),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final error = _error;
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: SingleChildScrollView(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(children: [
                        Container(
                          width: 44,
                          height: 44,
                          decoration: BoxDecoration(
                            color: Colors.black,
                            borderRadius: BorderRadius.circular(13),
                            border: Border.all(color: _accent, width: 2.5),
                            boxShadow: [
                              BoxShadow(
                                color: _accent.withValues(alpha: 0.35),
                                blurRadius: 12,
                              ),
                            ],
                          ),
                          alignment: Alignment.center,
                          child: const Text('F!',
                              style: TextStyle(color: _accent, fontWeight: FontWeight.w900, fontSize: 17)),
                        ),
                        const SizedBox(width: 12),
                        const Text('Furq! deck',
                            style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800)),
                        const Spacer(),
                        IconButton(
                          tooltip: 'Yeniden ara',
                          onPressed: _searching ? null : _search,
                          icon: const Icon(Icons.refresh),
                        ),
                      ]),
                      const SizedBox(height: 12),
                      _pcList(),
                    ],
                  ),
                ),
              ),
              const SizedBox(width: 24),
              Expanded(
                child: SingleChildScrollView(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const Text(
                        "PC'deki Furq! deck penceresinde görünen 6 haneli kodu gir.",
                        style: TextStyle(color: _muted),
                      ),
                      const SizedBox(height: 16),
                      TextField(
                        controller: _host,
                        keyboardType: TextInputType.url,
                        onChanged: (_) => setState(() {}),
                        decoration: const InputDecoration(
                          labelText: 'PC adresi',
                          hintText: '192.168.1.105',
                          border: OutlineInputBorder(),
                        ),
                      ),
                      const SizedBox(height: 12),
                      TextField(
                        controller: _code,
                        keyboardType: TextInputType.number,
                        maxLength: 6,
                        style: const TextStyle(fontSize: 24, letterSpacing: 8),
                        decoration: const InputDecoration(
                          labelText: 'Eşleştirme kodu',
                          border: OutlineInputBorder(),
                        ),
                        onSubmitted: (_) => _submit(),
                      ),
                      if (error != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 8),
                          child: Text(error, style: const TextStyle(color: _danger)),
                        ),
                      FilledButton(
                        onPressed: _submit,
                        style: FilledButton.styleFrom(padding: const EdgeInsets.all(16)),
                        child: const Text('Bağlan', style: TextStyle(fontSize: 18)),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class DeckScreen extends StatefulWidget {
  const DeckScreen({
    super.key,
    required this.host,
    required this.code,
    required this.onSettings,
  });

  final String host;
  final String code;
  final VoidCallback onSettings;

  @override
  State<DeckScreen> createState() => _DeckScreenState();
}

class _DeckScreenState extends State<DeckScreen> {
  late final WebViewController _web;
  bool _failed = false;
  Timer? _retryTimer;

  Uri get _url => Uri(
        scheme: 'http',
        host: widget.host.split(':').first,
        port: int.parse(widget.host.split(':').last),
        path: '/',
        queryParameters: {'token': widget.code},
      );

  @override
  void initState() {
    super.initState();
    _web = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted) // the deck UI is JS
      ..setBackgroundColor(_bg)
      ..setNavigationDelegate(
        NavigationDelegate(
          // Only ever show the configured PC; block any other navigation.
          onNavigationRequest: (request) {
            final uri = Uri.tryParse(request.url);
            final allowed = uri != null && uri.host == _url.host && uri.port == _url.port;
            return allowed ? NavigationDecision.navigate : NavigationDecision.prevent;
          },
          onWebResourceError: (error) {
            if (error.isForMainFrame ?? true) _showOffline();
          },
        ),
      )
      ..loadRequest(_url);
  }

  void _showOffline() {
    if (!mounted) return;
    setState(() => _failed = true);
    _retryTimer?.cancel();
    _retryTimer = Timer(const Duration(seconds: 5), _reload);
  }

  void _reload() {
    _retryTimer?.cancel();
    if (!mounted) return;
    setState(() => _failed = false);
    unawaited(_web.loadRequest(_url));
  }

  @override
  void dispose() {
    _retryTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      child: Scaffold(
        body: Stack(
          children: [
            WebViewWidget(controller: _web),
            if (_failed)
              _OfflinePanel(host: widget.host, onRetry: _reload, onSettings: widget.onSettings),
            // Hidden settings: long-press the top-left corner (the F! logo).
            Positioned(
              left: 0,
              top: 0,
              width: 56,
              height: 56,
              child: GestureDetector(
                behavior: HitTestBehavior.translucent,
                onLongPress: widget.onSettings,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _OfflinePanel extends StatelessWidget {
  const _OfflinePanel({required this.host, required this.onRetry, required this.onSettings});

  final String host;
  final VoidCallback onRetry;
  final VoidCallback onSettings;

  @override
  Widget build(BuildContext context) {
    return Container(
      color: _bg,
      alignment: Alignment.center,
      padding: const EdgeInsets.all(28),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(Icons.wifi_off, size: 56, color: _muted),
          const SizedBox(height: 16),
          Text("PC'ye ulaşılamıyor ($host)",
              textAlign: TextAlign.center, style: const TextStyle(fontSize: 18)),
          const SizedBox(height: 8),
          const Text(
            'PC açık ve Furq! deck çalışıyor mu? Telefon aynı Wi-Fi ağında mı? '
            '5 sn içinde tekrar denenecek.',
            textAlign: TextAlign.center,
            style: TextStyle(color: _muted),
          ),
          const SizedBox(height: 20),
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              FilledButton(onPressed: onRetry, child: const Text('Tekrar dene')),
              const SizedBox(width: 12),
              OutlinedButton(onPressed: onSettings, child: const Text('Ayarlar')),
            ],
          ),
        ],
      ),
    );
  }
}
