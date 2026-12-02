import 'package:flutter/material.dart';

import '../api.dart';
import '../widgets.dart';

/// 云端诊断回传卡片（支持公开版无密钥中转上报与私有库直传；未配置时自动隐藏）。
class OasDiagCard extends StatefulWidget {
  const OasDiagCard({
    super.key,
    this.api,
    this.compact = false,
  });

  final OasApi? api;
  final bool compact;

  @override
  State<OasDiagCard> createState() => _OasDiagCardState();
}

class _OasDiagCardState extends State<OasDiagCard> {
  OasApi get _api => widget.api ?? OasApi.i;

  Map<String, dynamic>? _status;
  bool _uploading = false;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final Map<String, dynamic> res = await _api.diagStatus();
    if (!mounted) return;
    setState(() {
      _status = res;
    });
  }

  bool get _configured => _status?['configured'] == true;
  bool get _autoUpload => _status?['auto_upload'] == true;
  String get _mode => '${_status?['mode'] ?? ''}'.trim();

  String _channelSubtitle() {
    if (_mode == 'relay') {
      return '匿名脱敏上传 · 不含密钥与密码';
    }
    final String repo = '${_status?['repo'] ?? ''}'.trim();
    if (repo.isNotEmpty) {
      return '私有库 $repo（已自动脱敏）';
    }
    return '已自动脱敏密钥与隐私字段';
  }

  String _formatSize(Object? raw) {
    final int bytes = (raw is num) ? raw.toInt() : 0;
    if (bytes <= 0) return '';
    if (bytes < 1024) return '${bytes}B';
    return '${(bytes / 1024).toStringAsFixed(0)}KB';
  }

  Future<void> _toggleAuto(bool value) async {
    if (_saving) return;
    setState(() => _saving = true);
    try {
      final Map<String, dynamic> res = await _api.diagConfigSave(<String, dynamic>{
        'enabled': true,
        'auto_upload': value,
      });
      if (!mounted) return;
      if (res['ok'] == true) {
        setState(() => _status = res);
        OasToast.show(context, value ? '已开启异常自动回传' : '已关闭自动回传（仍可手动上报）');
      } else {
        OasToast.show(context, '保存失败：${res['error'] ?? '未知错误'}');
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _promptAndUpload() async {
    if (_uploading) return;
    final TextEditingController noteCtrl = TextEditingController();
    bool includeShot = true;
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        final OasPalette p = dialogContext.oas;
        return StatefulBuilder(
          builder: (BuildContext ctx, void Function(void Function()) setLocal) {
            return AlertDialog(
              backgroundColor: p.surface,
              title: Text(
                '上报当前现场',
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: p.ink),
              ),
              content: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    '将打包运行日志、脱敏配置、调度状态与后台游戏截图上传至诊断服务，方便定位与修复问题（自动隐藏所有密钥和隐私字段）。',
                    style: TextStyle(fontSize: 12, color: p.inkDim, height: 1.4),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: noteCtrl,
                    maxLines: 2,
                    decoration: InputDecoration(
                      hintText: '可选备注（如：等任务没关游戏 / 探索卡住）',
                      hintStyle: TextStyle(fontSize: 12, color: p.inkDim),
                      border: const OutlineInputBorder(),
                      isDense: true,
                    ),
                  ),
                  const SizedBox(height: 8),
                  CheckboxListTile(
                    value: includeShot,
                    onChanged: (bool? v) => setLocal(() => includeShot = v ?? true),
                    contentPadding: EdgeInsets.zero,
                    dense: true,
                    controlAffinity: ListTileControlAffinity.leading,
                    title: Text(
                      '附带当前后台虚拟屏截图',
                      style: TextStyle(fontSize: 12.5, color: p.ink),
                    ),
                  ),
                ],
              ),
              actions: <Widget>[
                TextButton(
                  onPressed: () => Navigator.of(dialogContext).pop(false),
                  child: const Text('取消'),
                ),
                FilledButton(
                  onPressed: () => Navigator.of(dialogContext).pop(true),
                  child: const Text('立即上传'),
                ),
              ],
            );
          },
        );
      },
    );

    final String note = noteCtrl.text.trim();
    noteCtrl.dispose();
    if (confirmed != true || !mounted) return;

    setState(() => _uploading = true);
    try {
      final Map<String, dynamic> res = await _api.diagUpload(
        note: note,
        includeScreenshot: includeShot,
      );
      if (!mounted) return;
      if (res['ok'] == true) {
        final String sz = _formatSize(res['size_bytes']);
        final String shotTip = res['has_screenshot'] == true ? '含截图' : '无截图';
        OasToast.show(context, '现场已上传（$sz · $shotTip），感谢反馈');
        await _load();
      } else {
        OasToast.show(context, '上传失败：${res['error'] ?? '请检查网络'}');
      }
    } catch (e) {
      if (!mounted) return;
      OasToast.show(context, '上传失败：$e');
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  Future<void> _promptConfigureChannel() async {
    if (_saving) return;
    final ({String repo, String token})? picked =
        await showDialog<({String repo, String token})>(
      context: context,
      builder: (_) => _DiagChannelConfigDialog(
        initialRepo: '${_status?['repo'] ?? ''}'.trim(),
        alreadyConfigured: _configured,
      ),
    );
    if (picked == null || !mounted) return;
    final String repo = picked.repo;
    final String token = picked.token;
    if (repo.isEmpty || !repo.contains('/')) {
      OasToast.show(context, '请填写正确格式的仓库名（如 owner/repo）');
      return;
    }
    if (!_configured && token.isEmpty) {
      OasToast.show(context, '请填写 GitCode 访问令牌');
      return;
    }

    setState(() => _saving = true);
    try {
      final Map<String, dynamic> patch = <String, dynamic>{
        'repo': repo,
        'branch': 'main',
        'enabled': true,
        'auto_upload': true,
      };
      if (token.isNotEmpty) patch['token'] = token;
      final Map<String, dynamic> res = await _api.diagConfigSave(patch);
      if (!mounted) return;
      if (res['ok'] == true && res['configured'] == true) {
        setState(() => _status = res);
        OasToast.show(context, '已保存私有诊断通道（更新公开版不会丢失）');
      } else {
        OasToast.show(context, '保存失败：${res['error'] ?? '请检查仓库与令牌'}');
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final OasPalette p = context.oas;
    if (!_configured) {
      if (widget.compact) return const SizedBox.shrink();
      return Padding(
        padding: const EdgeInsets.only(top: 12),
        child: OasCard(
          padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
          onTap: _promptConfigureChannel,
          child: Row(
            children: <Widget>[
              Icon(Icons.cloud_upload_outlined, size: 18, color: p.inkDim),
              const SizedBox(width: 9),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      '云端诊断回传',
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: p.ink,
                      ),
                    ),
                    Text(
                      '未绑定通道 · 点此配置个人私有库（更新公开版不丢失）',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 11, color: p.inkDim),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              OasPill(
                text: '配置',
                color: p.gold,
                outlined: true,
                onTap: _promptConfigureChannel,
              ),
            ],
          ),
        ),
      );
    }
    final Map<String, dynamic>? last = _status?['last_upload'] is Map
        ? Map<String, dynamic>.from(_status!['last_upload'] as Map)
        : null;
    final String lastTime = '${last?['uploaded_at'] ?? ''}'.trim();
    final String shortTime =
        lastTime.length >= 16 ? lastTime.substring(5, 16) : lastTime;

    if (widget.compact) {
      return Padding(
        padding: const EdgeInsets.only(top: 10),
        child: OasCard(
          padding: const EdgeInsets.fromLTRB(13, 10, 13, 10),
          child: Row(
            children: <Widget>[
              Icon(Icons.cloud_upload_outlined, size: 18, color: p.jade),
              const SizedBox(width: 9),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      '云端诊断回传',
                      style: TextStyle(
                        fontSize: 12.5,
                        fontWeight: FontWeight.w700,
                        color: p.ink,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      shortTime.isNotEmpty
                          ? '${_autoUpload ? '异常自动上传' : '仅手动'} · 最近 $shortTime'
                          : (_autoUpload ? '任务报错 / 调度异常自动上报' : '随时可一键打包上传现场'),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 11, color: p.inkDim),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      '2-3天随机时间修复',
                      style: TextStyle(fontSize: 11, color: p.gold),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              OasPill(
                text: _uploading ? '上传中…' : '上报现场',
                color: p.jade,
                onTap: _uploading ? null : _promptAndUpload,
              ),
            ],
          ),
        ),
      );
    }

    final String channelSub = _channelSubtitle();
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: OasCard(
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            children: <Widget>[
              Icon(Icons.cloud_upload_outlined, size: 18, color: p.jade),
              const SizedBox(width: 8),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      '云端诊断回传',
                      style: TextStyle(
                        fontSize: 13.5,
                        fontWeight: FontWeight.w700,
                        color: p.ink,
                      ),
                    ),
                    Text(
                      channelSub,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 11, color: p.inkDim),
                    ),
                  ],
                ),
              ),
              OasPill(
                text: _autoUpload ? '自动已开' : '仅手动',
                color: _autoUpload ? p.jade : p.inkDim,
                dot: true,
              ),
              const SizedBox(width: 6),
              InkWell(
                borderRadius: BorderRadius.circular(999),
                onTap: _saving ? null : _promptConfigureChannel,
                child: Padding(
                  padding: const EdgeInsets.all(4),
                  child: Icon(Icons.tune_rounded, size: 16, color: p.inkDim),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Row(
            children: <Widget>[
              Expanded(
                child: Text(
                  '任务报错 / 调度异常自动上报',
                  style: TextStyle(fontSize: 12, color: p.inkSoft),
                ),
              ),
              Switch.adaptive(
                value: _autoUpload,
                onChanged: _saving ? null : _toggleAuto,
                activeColor: p.jade,
              ),
            ],
          ),
          Text(
            '2-3天随机时间修复',
            style: TextStyle(fontSize: 12, color: p.gold),
          ),
          if (last != null) ...<Widget>[
            const SizedBox(height: 4),
            Text(
              '最近上传：$shortTime · ${last['trigger'] ?? ''} · ${_formatSize(last['size_bytes'])}${last['has_screenshot'] == true ? ' · 含截图' : ''}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 11, color: p.inkDim),
            ),
          ],
          const SizedBox(height: 10),
          FilledButton.icon(
            onPressed: _uploading ? null : _promptAndUpload,
            icon: _uploading
                ? const SizedBox(
                    width: 14,
                    height: 14,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.bug_report_outlined, size: 16),
            label: Text(_uploading ? '正在打包并上传现场…' : '一键上报当前现场'),
          ),
        ],
      ),
      ),
    );
  }
}

class _DiagChannelConfigDialog extends StatefulWidget {
  const _DiagChannelConfigDialog({
    required this.initialRepo,
    required this.alreadyConfigured,
  });

  final String initialRepo;
  final bool alreadyConfigured;

  @override
  State<_DiagChannelConfigDialog> createState() =>
      _DiagChannelConfigDialogState();
}

class _DiagChannelConfigDialogState extends State<_DiagChannelConfigDialog> {
  late final TextEditingController _repoCtrl;
  late final TextEditingController _tokenCtrl;

  @override
  void initState() {
    super.initState();
    _repoCtrl = TextEditingController(text: widget.initialRepo);
    _tokenCtrl = TextEditingController();
  }

  @override
  void dispose() {
    _repoCtrl.dispose();
    _tokenCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final OasPalette p = context.oas;
    return AlertDialog(
      backgroundColor: p.surface,
      title: Text(
        '配置私有诊断通道',
        style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: p.ink),
      ),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              '配置仅保存在本机数据目录，后续更新公开版或在线热更不会丢失。',
              style: TextStyle(fontSize: 12, color: p.inkDim, height: 1.4),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _repoCtrl,
              decoration: InputDecoration(
                labelText: 'GitCode 私有仓库',
                hintText: '例如 owner/oas-diag-private',
                hintStyle: TextStyle(fontSize: 12, color: p.inkDim),
                border: const OutlineInputBorder(),
                isDense: true,
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _tokenCtrl,
              obscureText: true,
              decoration: InputDecoration(
                labelText: 'GitCode 访问令牌（Token）',
                hintText: widget.alreadyConfigured
                    ? '留空保持当前已保存的令牌'
                    : '粘贴个人访问令牌',
                hintStyle: TextStyle(fontSize: 12, color: p.inkDim),
                border: const OutlineInputBorder(),
                isDense: true,
              ),
            ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          onPressed: () => Navigator.of(context).pop((
            repo: _repoCtrl.text.trim(),
            token: _tokenCtrl.text.trim(),
          )),
          child: const Text('保存并启用'),
        ),
      ],
    );
  }
}
