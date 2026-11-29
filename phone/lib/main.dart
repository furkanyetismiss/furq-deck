import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:wakelock_plus/wakelock_plus.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';

const _kHost = 'host';
const _kCode = 'code';
const _kMac = 'mac';
const _defaultPort = 8765;
const _discoveryPort = 8766;
const _wolPort = 9;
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

/// Parses "AA:BB:CC:DD:EE:FF" or "AA-BB-CC-DD-EE-FF" into 6 bytes; null if invalid.
List<int>? parseMac(String? raw) {
  if (raw == null) return null;
  final parts = raw.trim().split(RegExp(r'[:-]'));
  if (parts.length != 6) return null;
  final out = <int>[];
  for (final p in parts) {
    if (p.length != 2) return null;
    final v = int.tryParse(p, radix: 16);
    if (v == null) return null;
    out.add(v);
  }
  return out;
}

/// Builds a standard 102-byte Wake-on-LAN magic packet (6x 0xFF + 16x MAC).
Uint8List buildWolPacket(List<int> mac) {
  final packet = Uint8List(6 + 16 * 6);
  for (var i = 0; i < 6; i++) {
    packet[i] = 0xFF;
  }
  for (var i = 0; i < 16; i++) {
    for (var j = 0; j < 6; j++) {
      packet[6 + i * 6 + j] = mac[j];
    }
  }
  return packet;
}

/// Broadcasts a Wake-on-LAN magic packet on UDP port 9 to wake the PC.
Future<bool> sendWakeOnLan(String mac) async {
  final bytes = parseMac(mac);
  if (bytes == null) return false;
  final packet = buildWolPacket(bytes);
  RawDatagramSocket? socket;
  try {
    socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    socket.broadcastEnabled = true;
    final bcast = InternetAddress('255.255.255.255');
    for (var i = 0; i < 3; i++) {
      socket.send(packet, bcast, _wolPort);
      await Future<void>.delayed(const Duration(milliseconds: 120));
    }
    return true;
  } on SocketException {
    return false;
  } finally {
    socket?.close();
  }
}

/// A PC that answered the LAN discovery probe.
class FoundPc {
  const FoundPc(this.name, this.host, {this.mac});
  final String name;
  final String host;
  final String? mac;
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
    final rawMac = data['mac'];
    final mac = rawMac is String && parseMac(rawMac) != null ? rawMac.trim().toUpperCase() : null;
    return FoundPc(name, '$address:$port', mac: mac);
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
  String? _mac;

  @override
  void initState() {
    super.initState();
    _host = widget.prefs.getString(_kHost);
    _code = widget.prefs.getString(_kCode);
    _mac = widget.prefs.getString(_kMac);
  }

  Future<void> _save(String host, String code, {String? mac}) async {
    await widget.prefs.setString(_kHost, host);
    await widget.prefs.setString(_kCode, code);
    if (mac != null && parseMac(mac) != null) {
      await widget.prefs.setString(_kMac, mac);
    }
    if (!mounted) return;
    setState(() {
      _host = host;
      _code = code;
      if (mac != null && parseMac(mac) != null) _mac = mac;
    });
  }

  Future<void> _saveMac(String mac) async {
    if (parseMac(mac) == null || mac == _mac) return;
    await widget.prefs.setString(_kMac, mac);
    if (mounted) setState(() => _mac = mac);
  }

  Future<void> _updateHost(String host, {String? mac}) async {
    if (host == _host) return;
    await widget.prefs.setString(_kHost, host);
    if (mac != null && parseMac(mac) != null) {
      await widget.prefs.setString(_kMac, mac);
    }
    if (!mounted) return;
    setState(() {
      _host = host;
      if (mac != null && parseMac(mac) != null) _mac = mac;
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
    return DeckScreen(
      key: ValueKey('$host|$code'),
      host: host,
      code: code,
      mac: _mac,
      onMac: _saveMac,
      onHostChanged: _updateHost,
      onSettings: _openSettings,
    );
  }
}

class SetupScreen extends StatefulWidget {
  const SetupScreen({super.key, this.initialHost, required this.onSave});

  final String? initialHost;
  final Future<void> Function(String host, String code, {String? mac}) onSave;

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
    final matched = _found.where((pc) => pc.host == host).firstOrNull;
    await widget.onSave(host, _code.text.trim(), mac: matched?.mac);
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
    this.mac,
    required this.onMac,
    required this.onHostChanged,
    required this.onSettings,
  });

  final String host;
  final String code;
  final String? mac;
  final Future<void> Function(String mac) onMac;
  final Future<void> Function(String host, {String? mac}) onHostChanged;
  final VoidCallback onSettings;

  @override
  State<DeckScreen> createState() => _DeckScreenState();
}

class _DeckScreenState extends State<DeckScreen> {
  late final WebViewController _web;
  bool _loading = true;
  bool _failed = false;
  String? _errorDetail;
  Timer? _retryTimer;
  Timer? _loadTimeout;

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
    unawaited(_fetchMac());
    _web = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted) // the deck UI is JS
      ..setBackgroundColor(_bg)
      ..setOnConsoleMessage((msg) {
        if (msg.level == JavaScriptLogLevel.error && mounted && _loading) {
          _showOffline('WebView JS hatası: ${msg.message}');
        }
      })
      ..setNavigationDelegate(
        NavigationDelegate(
          // Only ever show the configured PC; block any other navigation.
          onNavigationRequest: (request) {
            final uri = Uri.tryParse(request.url);
            final allowed = uri != null && uri.host == _url.host && uri.port == _url.port;
            return allowed ? NavigationDecision.navigate : NavigationDecision.prevent;
          },
          onPageStarted: (_) {
            if (!mounted) return;
            setState(() {
              _loading = true;
              _failed = false;
            });
            _armLoadTimeout();
          },
          onPageFinished: (_) {
            _loadTimeout?.cancel();
            if (mounted && _loading) setState(() => _loading = false);
            unawaited(_fetchMac());
          },
          onHttpError: (error) {
            final code = error.response?.statusCode;
            if (code != null && code >= 400) {
              _showOffline('Sunucu HTTP $code döndü (${widget.host})');
            }
          },
          onWebResourceError: (error) {
            if (error.isForMainFrame == true) {
              _showOffline('Bağlantı hatası: ${error.description}');
            }
          },
        ),
      );
    final platform = _web.platform;
    if (platform is AndroidWebViewController) {
      unawaited(platform.setMediaPlaybackRequiresUserGesture(false));
    }
    _armLoadTimeout();
    unawaited(_web.loadRequest(_url));
  }

  bool _rediscovering = false;
  Future<void> _tryRediscover() async {
    if (_rediscovering || !mounted) return;
    _rediscovering = true;
    try {
      final pcs = await discoverPcs(listenFor: const Duration(milliseconds: 1400));
      if (!mounted || pcs.isEmpty) return;
      FoundPc? match;
      if (widget.mac != null) {
        match = pcs.where((p) => p.mac == widget.mac).firstOrNull;
      }
      match ??= pcs.length == 1 ? pcs.first : null;
      if (match != null && match.host != widget.host) {
        await widget.onHostChanged(match.host, mac: match.mac);
      }
    } finally {
      _rediscovering = false;
    }
  }

  void _armLoadTimeout() {
    _loadTimeout?.cancel();
    _loadTimeout = Timer(const Duration(seconds: 8), () {
      if (mounted && _loading && !_failed) {
        _showOffline('Sayfa 8 sn içinde yüklenemedi (${widget.host}). Aynı Wi-Fi ve Güvenlik Duvarını kontrol et.');
      }
    });
  }

  Future<void> _fetchMac() async {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 3);
    try {
      final req = await client.getUrl(_url.replace(path: '/api/info', queryParameters: {}));
      final res = await req.close();
      if (res.statusCode != 200) return;
      final body = await utf8.decodeStream(res);
      final data = jsonDecode(body);
      if (data is Map && data['mac'] is String && (data['mac'] as String).isNotEmpty) {
        await widget.onMac((data['mac'] as String).trim().toUpperCase());
      }
    } catch (_) {
      // ignore offline / non-JSON replies
    } finally {
      client.close(force: true);
    }
  }

  void _showOffline([String? detail]) {
    _loadTimeout?.cancel();
    if (!mounted) return;
    setState(() {
      _loading = false;
      _failed = true;
      _errorDetail = detail;
    });
    _retryTimer?.cancel();
    _retryTimer = Timer(const Duration(seconds: 6), _reload);
    unawaited(_tryRediscover());
  }

  void _reload() {
    _retryTimer?.cancel();
    if (!mounted) return;
    setState(() {
      _failed = false;
      _loading = true;
      _errorDetail = null;
    });
    _armLoadTimeout();
    unawaited(_web.loadRequest(_url));
  }

  Widget _buildWebView() {
    final platform = _web.platform;
    if (platform is AndroidWebViewController) {
      return WebViewWidget.fromPlatformCreationParams(
        params: AndroidWebViewWidgetCreationParams(
          controller: platform,
          displayWithHybridComposition: true,
        ),
      );
    }
    return WebViewWidget(controller: _web);
  }

  @override
  void dispose() {
    _retryTimer?.cancel();
    _loadTimeout?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      child: Scaffold(
        body: Stack(
          children: [
            _buildWebView(),
            if (_loading && !_failed)
              Container(
                color: _bg,
                alignment: Alignment.center,
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const SizedBox(width: 28, height: 28, child: CircularProgressIndicator(strokeWidth: 2.5)),
                    const SizedBox(height: 14),
                    Text("PC'ye bağlanılıyor (${widget.host})…", style: const TextStyle(color: _muted)),
                    const SizedBox(height: 16),
                    OutlinedButton(onPressed: widget.onSettings, child: const Text('Ayarlar')),
                  ],
                ),
              ),
            if (_failed)
              _OfflinePanel(
                host: widget.host,
                mac: widget.mac,
                detail: _errorDetail,
                onRetry: _reload,
                onSettings: widget.onSettings,
              ),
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

class _OfflinePanel extends StatefulWidget {
  const _OfflinePanel({
    required this.host,
    this.mac,
    this.detail,
    required this.onRetry,
    required this.onSettings,
  });

  final String host;
  final String? mac;
  final String? detail;
  final VoidCallback onRetry;
  final VoidCallback onSettings;

  @override
  State<_OfflinePanel> createState() => _OfflinePanelState();
}

class _OfflinePanelState extends State<_OfflinePanel> {
  String? _wolNote;
  bool _sending = false;

  Future<void> _wake() async {
    final mac = widget.mac;
    if (mac == null || _sending) return;
    setState(() {
      _sending = true;
      _wolNote = 'Uyandırma paketi gönderiliyor…';
    });
    final ok = await sendWakeOnLan(mac);
    if (!mounted) return;
    setState(() {
      _sending = false;
      _wolNote = ok
          ? 'PC\'ye uyandırma paketi gönderildi ($mac). Açılınca otomatik bağlanacak.'
          : 'Uyandırma paketi gönderilemedi (Wi-Fi bağlantısını kontrol et).';
    });
  }

  @override
  Widget build(BuildContext context) {
    final mac = widget.mac;
    final note = _wolNote;
    return Container(
      color: _bg,
      alignment: Alignment.center,
      padding: const EdgeInsets.all(28),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(Icons.wifi_off, size: 52, color: _muted),
          const SizedBox(height: 14),
          Text("PC'ye ulaşılamıyor (${widget.host})",
              textAlign: TextAlign.center, style: const TextStyle(fontSize: 18)),
          const SizedBox(height: 8),
          Text(
            note ??
                widget.detail ??
                'PC açık ve Furq! deck çalışıyor mu? Telefon aynı Wi-Fi ağında mı? '
                    '6 sn içinde tekrar denenecek.',
            textAlign: TextAlign.center,
            style: TextStyle(color: note != null ? _accent : _muted),
          ),
          const SizedBox(height: 20),
          Wrap(
            spacing: 12,
            runSpacing: 10,
            alignment: WrapAlignment.center,
            children: [
              if (mac != null)
                FilledButton.icon(
                  onPressed: _sending ? null : _wake,
                  icon: const Icon(Icons.power_settings_new),
                  label: const Text("PC'yi Aç (WoL)"),
                ),
              FilledButton.tonal(onPressed: widget.onRetry, child: const Text('Tekrar dene')),
              OutlinedButton(onPressed: widget.onSettings, child: const Text('Ayarlar')),
            ],
          ),
        ],
      ),
    );
  }
}
