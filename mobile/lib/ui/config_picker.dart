import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'task_names.dart';
import 'widgets.dart';

/// 保留配置列表，导入后在原弹层刷新，由用户明确决定是否切换。
class OasConfigPicker extends StatefulWidget {
  const OasConfigPicker({super.key, required this.names, required this.api});

  final List<String> names;
  final OasApi api;

  @override
  State<OasConfigPicker> createState() => _OasConfigPickerState();
}

class _OasConfigPickerState extends State<OasConfigPicker> {
  static const MethodChannel _channel = MethodChannel('oasx/system');
  late List<String> _names;
  bool _importing = false;

  @override
  void initState() {
    super.initState();
    _names = List<String>.of(widget.names);
  }

  Future<void> _import() async {
    if (_importing) return;
    setState(() => _importing = true);
    try {
      final Map<Object?, Object?>? file =
          await _channel.invokeMapMethod<Object?, Object?>('pickConfig');
      if (!mounted || file == null) return;
      final Object? name = file['file_name'];
      final Object? bytes = file['bytes'];
      if (name is! String || bytes is! Uint8List) {
        OasToast.show(context, '读取配置文件失败，请重新选择');
        return;
      }
      final Map<String, dynamic> result =
          await widget.api.importConfig(name, bytes);
      if (!mounted) return;
      if (result['ok'] != true) {
        OasToast.show(context, result['error'] as String);
        return;
      }
      final String configName = result['config_name'] as String;
      final List<String> tasks =
          (result['enabled_tasks'] as List).cast<String>();
      setState(
          () => _names = (result['configs'] as List).cast<String>().toList());
      final bool? select = await showDialog<bool>(
        context: context,
        builder: (BuildContext c) => AlertDialog(
          title: const Text('配置导入成功'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text('配置名称：$configName'),
                if (result['renamed'] == true) const Text('存在同名配置，已自动使用新名称保存。'),
                const SizedBox(height: 12),
                Text('已启用任务（${tasks.length} 项）'),
                const SizedBox(height: 6),
                Text(tasks.isEmpty
                    ? '没有启用的任务'
                    : tasks.map(taskDisplayName).join('、')),
                const SizedBox(height: 12),
                const Text('是否设为当前配置？切换后不会自动启动托管。'),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(c).pop(false),
              child: const Text('暂不切换'),
            ),
            TextButton(
              onPressed: () => Navigator.of(c).pop(true),
              child: const Text('设为当前'),
            ),
          ],
        ),
      );
      if (!mounted || select != true) return;
      final bool saved = await widget.api.selectConfig(configName);
      if (!mounted) return;
      OasToast.show(context, saved ? '已切换到 $configName，下次启动托管就用它' : '保存配置选择失败');
    } on PlatformException catch (error) {
      if (!mounted) return;
      // 只按约定错误码显示固定提示，不显示原生异常信息。
      OasToast.show(
          context,
          switch (error.code) {
            'config_too_large' => '配置文件不能超过 4 MiB',
            'config_not_json' => '请选择 .json 配置文件',
            'config_busy' => '正在导入配置，请稍候',
            _ => '读取配置文件失败，请重新选择',
          });
    } catch (_) {
      if (mounted) OasToast.show(context, '导入配置失败，请稍后重试');
    } finally {
      if (mounted) setState(() => _importing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final OasPalette p = context.oas;
    final String activeConfig = widget.api.activeConfig;
    return PopScope(
      canPop: !_importing,
      child: Container(
        margin: const EdgeInsets.all(12),
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 18),
        decoration: BoxDecoration(
          color: p.surface,
          borderRadius: BorderRadius.circular(kRadiusCard),
          border: Border.all(color: p.line),
        ),
        child: ListView(
          padding: EdgeInsets.zero,
          shrinkWrap: true,
          children: <Widget>[
            Text('选择配置（账号）',
                style: OasFont.song(
                    size: 15, color: p.ink, weight: FontWeight.w700)),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton(
                onPressed:
                    _importing ? null : () => Navigator.of(context).pop(),
                child: const Text('取消'),
              ),
            ),
            const SizedBox(height: 10),
            OutlinedButton.icon(
              onPressed: _importing ? null : _import,
              icon: _importing
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.file_open_outlined),
              label: Text(_importing ? '正在导入…' : '导入 JSON 配置（最大 4 MiB）'),
            ),
            const SizedBox(height: 10),
            if (_names.isEmpty) const Text('暂无可用配置，可导入 JSON 配置或稍后重试读取列表。'),
            for (final String name in _names)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: AbsorbPointer(
                  absorbing: _importing,
                  child: OasSoftButton(
                    label: name == activeConfig ? '$name（当前）' : name,
                    color: name == activeConfig ? p.vermilion : p.inkSoft,
                    onTap: () => Navigator.of(context).pop(name),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
