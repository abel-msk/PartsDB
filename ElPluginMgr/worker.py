"""Standalone worker copied alongside the SDK into each plugin environment."""
from pathlib import Path
import sys

# -I isolates the interpreter; only this copied runtime is added explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from contextlib import redirect_stdout
from dataclasses import asdict
import importlib
import json
import traceback

from ElPartsPluginApi import Plugin, PLUGIN_TYPE_IMPORT, PLUGIN_TYPE_SHIPMENT_TRACKING, PLUGIN_TYPES
from ElPartsPluginApi.importers import PluginError, ProjectImporter
from ElPartsPluginApi.importers.context import ImportContext
from ElPartsPluginApi.importers.manifest import PluginManifest
from ElPluginMgr.protocol import (PROTOCOL_VERSION, MAX_MESSAGE_BYTES, json_text,
                                  project_to_dict, validate_formats, validate_tracking_result)


def emit(event):
    event = dict(event, protocol_version=PROTOCOL_VERSION)
    line = json_text(event)
    if len(line.encode('utf-8')) > MAX_MESSAGE_BYTES:
        raise PluginError('Plugin message exceeds the size limit')
    sys.__stdout__.write(line + '\n')
    sys.__stdout__.flush()


def main():
    try:
        line = sys.stdin.buffer.readline(MAX_MESSAGE_BYTES + 1)
        if len(line) > MAX_MESSAGE_BYTES:
            raise PluginError('Request exceeds the size limit')
        request = json.loads(line)
        if request.get('protocol_version') != PROTOCOL_VERSION:
            raise PluginError('Incompatible worker protocol')
        manifest = PluginManifest.from_dict(request['manifest'])
        module, name = manifest.entry_point.split(':')
        with redirect_stdout(sys.stderr):
            cls = getattr(importlib.import_module(module), name)
            if not isinstance(cls, type) or not issubclass(cls, Plugin):
                raise PluginError('Entry point must implement Plugin')
            importer = cls()
            actual_type = importer.get_plugin_type()
            if (not isinstance(actual_type, str) or actual_type not in PLUGIN_TYPES or actual_type != manifest.plugin_type
                    or actual_type != request.get('expected_type')):
                raise PluginError('Plugin type does not match the manifest or requested operation')
            if isinstance(importer, ProjectImporter) != (actual_type == PLUGIN_TYPE_IMPORT):
                raise PluginError('ProjectImporter must declare the project import type')
            importer.context = ImportContext(emit=emit)
            if request['action'] == 'inspect':
                result = (validate_formats([asdict(f) for f in importer.get_import_formats()])
                          if actual_type == PLUGIN_TYPE_IMPORT else [])
            elif request['action'] == 'import':
                if actual_type != PLUGIN_TYPE_IMPORT:
                    raise PluginError('Expected an import plugin')
                importer.context.progress(0, None, 'Reading project')
                result = project_to_dict(importer.import_project(request['source_uri']))
                importer.context.progress(1, 1, 'Project read')
            elif request['action'] == 'track':
                if actual_type != PLUGIN_TYPE_SHIPMENT_TRACKING:
                    raise PluginError('Expected a shipment-tracking plugin')
                track = getattr(importer, 'track_shipment', None)
                if not callable(track):
                    raise PluginError('Shipment-tracking plugin must implement track_shipment')
                number = request.get('tracking_number')
                if not isinstance(number, str) or not number.strip():
                    raise PluginError('Enter a tracking number')
                configure = getattr(importer, 'configure_tracking', None)
                if callable(configure):
                    browser_path = request.get('browser_path', '')
                    if not isinstance(browser_path, str):
                        raise PluginError('Invalid browser path')
                    configure(browser_path=browser_path)
                configure_delivery = getattr(importer, 'configure_delivery', None)
                if callable(configure_delivery):
                    delivery_id = request.get('delivery_id', '')
                    if not isinstance(delivery_id, str):
                        raise PluginError('Invalid delivery ID')
                    configure_delivery(delivery_id=delivery_id)
                result = validate_tracking_result(track(number))
            else:
                raise PluginError('Unknown worker action')
        emit({'type': 'result', 'result': result, 'plugin_type': actual_type})
        return 0
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        emit({'type': 'error', 'error_type': type(exc).__name__, 'message': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
