"""Window texts for the bilingual interface, independent of generated Qt forms.

Call the matching function after setupUi and again when the language changes.
Only interface texts are updated; user input and widget state are preserved.
"""
from ElConstants import APP_PROJECT_URL
from ElTranslations import currentLanguage, translate


def mainWindowTexts(window):
    """Apply localized main window captions without changing user data.

    @param window [MainWindow] Initialized main form with its application menus.
    @return [None] No value is returned."""
    ui = window
    window.setWindowTitle(translate("PartsDB", "Electronic parts workbench"))
    ui.searchBtn.setText(translate("MainWindow", "Search"))
    ui.EditHdrBtn.setText(translate("MainWindow", "Edit Header"))
    ui.CloneHdrBtn.setText(translate("MainWindow", "Propagate Header"))
    ui.addPartBtn.setText(translate("MainWindow", "Add Part"))
    ui.DelPartBtn.setText(translate("MainWindow", "Delete Part"))
    ui.delTypeBtn.setText(translate("MainWindow", "Delete"))
    ui.addTypeBtn.setText(translate("MainWindow", "Add"))
    ui.addDocBtn.setText(translate("MainWindow", "Attach Document"))
    ui.delDocBtn.setText(translate("MainWindow", "Remove Document"))
    ui.docListWidget.setToolTip(translate('Documents', 'Drop files, PDF/image URLs or pictures here, or paste from the clipboard.'))
    ui.view.setTabText(ui.view.indexOf(ui.catalog_tab), translate("MainWindow", "Catalog"))
    window.fileMenu.setTitle(translate("PartsDB", "File"))
    window.setupMenu.setTitle(translate("PartsDB", "Setup"))
    window.languageMenu.setTitle(translate("PartsDB", "Language"))
    if window.helpMenu is not None:
        window.helpMenu.setTitle(translate("About", "Help"))
    window.aboutAction.setText(translate("About", "About PartsDB"))


def aboutWindowTexts(version, build):
    """Translate the title and contents of the About dialog.

    @param version [str] Application release version.
    @param build [str] Build number for the running application.
    @return [tuple[str, str]] Dialog title and formatted details.
    """
    title = translate("About", "About PartsDB")
    release = translate("About", "Version {version} · Build {build}").format(version=version, build=build)
    description = translate("About", "PartsDB helps you manage electronic components, project parts and orders.")
    return title, (
        f'<p><b>PartsDB</b><br>{release}</p><p>{description}</p>'
        f'<p><a href="{APP_PROJECT_URL}">GitHub</a></p>'
    )


def tabMenuTexts(window):
    """Apply localized tab and command captions to the main menu.

    @param window [MainWindow] Form with localized tabs and action bindings.
    @return [None] Update menu titles and action captions.
    """
    menu_captions = {
        window.addTypeBtn: translate("PartsDB", "Add Section"),
        window.delTypeBtn: translate("PartsDB", "Delete Section"),
        window.reset_cmd: translate("ProjectSelector", "Unlink from Catalog"),
        window.p_link_cmd: translate("ProjectSelector", "Link to Catalog"),
    }
    edit, copy, paste = editMenuTexts()
    window.editMenu.setTitle(edit)
    window.copyAction.setText(copy)
    window.pasteAction.setText(paste)
    for menu, tab, bindings in window.tabMenuBindings:
        menu.setTitle(window.view.tabText(window.view.indexOf(tab)))
        for action, button in bindings:
            action.setText(menu_captions.get(button, button.text()))


def selectCatalogSectionText():
    """Return the localized prompt for selecting a section in the Catalog tree.

    @return [str] Section selection prompt.
    """
    return translate("PartsDB", "Select a section in the tree.")


def selectCatalogPartText():
    """Return the warning for catalog commands without a focused part.

    @return [str] Part selection prompt.
    """
    return translate("Documents", "Select a part in the catalog table.")


def editMenuTexts():
    """Return the localized Edit menu captions. @return [tuple[str, str, str]] Edit, Copy and Paste."""
    if currentLanguage() == 'ru':
        return 'Правка', 'Копировать', 'Вставить'
    return 'Edit', 'Copy', 'Paste'


def imageContextMenuTexts():
    """Return localized icon menu captions. @return [tuple[str, str]] Copy Image and Paste Image."""
    if currentLanguage() == 'ru':
        return 'Копировать изображение', 'Вставить изображение'
    return 'Copy Image', 'Paste Image'


def documentImportTexts():
    """Translate document-zone actions. @return [dict[str, str]] Import title, paste action and selection hint."""
    return {'title': translate('Documents', 'Attach document'),
            'paste': translate('Documents', 'Paste document'),
            'select': translate('Documents', 'Select a part first.')}


def documentImportErrorText(message):
    """Translate known import failures. @param message [str]. @return [str] Localized error or diagnostic."""
    return {'Catalog section no longer exists': translate('Documents', 'Catalog section no longer exists'),
            'Document folder is outside documents_path': translate('Documents', 'Document folder is outside documents_path'),
            'Document is too large': translate('Documents', 'Document is too large'),
            'The URL is not a PDF or an image': translate('Documents', 'The URL is not a PDF or an image'),
            'The clipboard does not contain an image': translate('Documents', 'The clipboard does not contain an image'),
            'Cannot save document image': translate('Documents', 'Cannot save document image'),
            'Unsupported document URL': translate('Documents', 'Unsupported document URL')}.get(message, message)


def orderWindowTexts(window):
    """Translate the separate Orders tab and its action buttons.

    @param window [MainWindow] Form containing the order widgets.
    @return [None] Update captions without changing order data or selection.
    """
    ui = window
    ui.view.setTabText(ui.view.indexOf(ui.orders_tab), translate("MainWindow", "Orders"))
    ui.view_order_cmd.setText(translate("MainWindow", "View order"))
    ui.create_order_cmd.setText(translate("MainWindow", "Create Order"))
    ui.ord_proj_open_cmd.setText(translate('MainWindow', 'Open project'))
    ui.track_order_cmd.setText(translate("MainWindow", "Track delivery"))
    ui.o_search_cmd.setToolTip(translate("MainWindow", "Search"))
    ui.order_complete_cmd.setText(translate("Orders", "Complete order"))
    ui.label_11.setText(translate("MainWindow", "Order by part"))
    ui.label_10.setText(translate("MainWindow", "Ordered part"))
    ui.toolBox_3.setItemText(ui.toolBox_3.indexOf(ui.cur_order_tab), translate("MainWindow", "Current orders"))
    ui.toolBox_3.setItemText(ui.toolBox_3.indexOf(ui.old_hist_tab), translate("MainWindow", "Order History"))


def projWindowTexts(window):
    """Apply localized captions to the Projects tab.

    @param window [MainWindow] Main form containing project actions, labels and tables.
    @return [None] No value is returned."""
    ui = window
    ui.label.setText(translate("MainWindow", "Projects Folders"))
    ui.proj_remove_cmd.setText(translate("MainWindow", "Remove project"))
    ui.proj_add_cmd.setText(translate("MainWindow", "Add Project"))
    ui.d_prj_open_cmd.setText(translate('MainWindow', 'Open App'))
    ui.order_part_cmd.setText(translate('MainWindow', 'Order part'))
    ui.d_prj_reload_cmd.setText(translate("MainWindow", "Reload Data"))
    # ui.label_15.setText(translate("MainWindow", "Project parts"))
    ui.label_13.setText(translate("MainWindow", "Reservation status"))
    ui.view.setTabText(ui.view.indexOf(ui.project_tab), translate("MainWindow", "Projects"))
    ui.label_2.setText(translate("MainWindow", "Last Import"))
    ui.label_3.setText(translate("MainWindow", "Imported by"))
    ui.label_4.setText(translate('ProjectSelector', 'Sections'))
    ui.label_7.setText(translate('ProjectSelector', 'Parts'))
    ui.label_8.setText(translate('MainWindow', 'Parts in Catalog'))
    ui.label_6.setText(translate('ProjectSelector', 'Properties'))
    ui.p_link_cmd.setText(translate('ProjectSelector', 'Link'))
    ui.candidat_lbl.setText(translate('ProjectSelector', 'Candidates'))
    ui.label_5.setText(translate("MainWindow", "Refresh date"))
    ui.d_proj_link_cmd.setText(translate("MainWindow", "Auto Link Part"))
    ui.reset_cmd.setText(translate('ProjectSelector', 'Reset'))
    ui.search_cmd.setToolTip(translate('MainWindow', 'Search'))


def pluginsDialogTexts(window):
    """Apply plugin manager captions before the selected card is redisplayed.

    @param window [PluginsDialog] Initialized plugin dialog containing its generated ui object.
    @return [None] No value is returned."""
    ui = window.ui
    window.setWindowTitle(translate("PluginsDialog", "Plugins"))
    ui.label.setText(translate("PluginsDialog", "Installed plugins"))
    ui.pl_add_file_cmd.setText(translate("PluginsDialog", "Install from file..."))
    ui.pl_delete.setText(translate("PluginsDialog", "Remove"))
    ui.pl_name.setText(translate("PluginsDialog", "Select a plugin"))
    ui.pl_descr.clear()
    ui.label_2.setText(translate("PluginsDialog", "Author"))
    ui.label_4.setText(translate("PluginsDialog", "Type"))
    ui.label_5.setText(translate("PluginsDialog", "Version"))
    ui.label_6.setText(translate("PluginsDialog", "Enabled"))
    ui.pl_author.clear()
    ui.pl_type.clear()
    ui.pl_version.clear()
    ui.pushButton_3.setText(translate("PluginsDialog", "Settings"))
    ui.pushButton_2.setText(translate("PluginsDialog", "Logs"))
    ui.pushButton.setText(translate("PluginsDialog", "Close"))
    ui.label_3.setText(translate('PluginsDialog', 'Application path'))
    ui.label_7.setText(translate('PluginsDialog', 'Arguments'))
    ui.get_path_cmd.setToolTip(translate('PluginsDialog', 'Select application'))
    ui.info.setHtml(translate('PluginsDialog', '<p><b>Application path:</b> Path to the application executable.</p>'
                            '<p><b>Arguments:</b> Use {file} for the project file path. Quote arguments containing spaces.</p>'))
    ui.app_params_input.setToolTip(translate('PluginsDialog', 'Use {file} for the project file path. Quote arguments containing spaces.'))
    ui.pl_status.clear()
    ui.pushButton_3.setToolTip(translate("PluginWorkflow", "This plugin has no configurable settings"))


def appPathDialogTexts(window):
    """Apply document application editor labels, help and standard button captions.

    @param window [QWidget] Initialized window exposing the widgets required by this text function.
    @return [None] Updated captions or completed maintenance operation."""
    ui = window.ui
    window.setWindowTitle(translate("PartsDB", "Document applications"))
    ui.addBtn.setText(translate("AppPathDialog", "Add"))
    ui.delBtn.setText(translate("AppPathDialog", "Delete"))
    ui.label_2.setText(translate("AppPathDialog", "App exec path:"))
    ui.appOpenBtn.setText(translate("AppPathDialog", "..."))
    ui.textBrowser.setHtml(translate("AppPathDialog", "<!DOCTYPE HTML PUBLIC \"-//W3C//DTD HTML 4.0//EN\" \"http://www.w3.org/TR/REC-html40/strict.dtd\">\n"
        "<html><head><meta name=\"qrichtext\" content=\"1\" /><style type=\"text/css\">\n"
        "p, li { white-space: pre-wrap; }\n"
        "</style></head><body style=\" font-family:\'.AppleSystemUIFont\'; font-size:13pt; font-weight:400; font-style:normal;\">\n"
        "<p style=\" margin-top:0px; margin-bottom:0px; margin-left:0px; margin-right:0px; -qt-block-indent:0; text-indent:0px;\"><span style=\" font-weight:600;\">App name</span>: the name for this rule</p>\n"
        "<p style=\" margin-top:0px; margin-bottom:0px; margin-left:0px; margin-right:0px; -qt-block-indent:0; text-indent:0px;\"><span style=\" font-weight:600;\">App exec path:</span> The path to executable</p>\n"
        "<p style=\" margin-top:0px; margin-bottom:0px; margin-left:0px; margin-right:0px; -qt-block-indent:0; text-indent:0px;\"><span style=\" font-weight:600;\">Params format: </span> the string will send to executables  use {file} placeholder for insert document file path</p>\n"
        "<p style=\" margin-top:0px; margin-bottom:0px; margin-left:0px; margin-right:0px; -qt-block-indent:0; text-indent:0px;\"><span style=\" font-weight:600;\">Doc file extension:</span>  Document file extension for witch we are use this executables</p></body></html>"))
    ui.saveBtn.setText(translate("AppPathDialog", "Save"))
    ui.label.setText(translate("AppPathDialog", "App name:"))
    ui.label_4.setText(translate("AppPathDialog", "Doc file extension:"))
    ui.label_3.setText(translate("AppPathDialog", "Params format:"))
    dialogButtonTexts(ui.buttonBox)


def headerEditDialogTexts(window):
    """Apply header editor labels, automatic icon text and standard button captions.

    @param window [QWidget] Initialized window exposing the widgets required by this text function.
    @return [None] Updated captions or completed maintenance operation."""
    ui = window.ui
    window.setWindowTitle(translate("HdrEditDialog", "Edit headers"))
    ui.label.setText(translate("HdrEditDialog", "Section:"))
    ui.label_2.setText(translate("HdrEditDialog", "Default part icon:"))
    ui.icon_selector.setItemText(0, translate("PartsDB", "Auto (from parent section / built-in rule)"))
    dialogButtonTexts(ui.buttonBox)


def headerEditColumnTexts():
    """Return localized setting titles for the header editor table.

    @return [dict[str, str]] Setting names mapped to captions for the active language.
    """
    return {"field_name": translate("PartsDB", "Field"),
            "display": translate("PartsDB", "Title"),
            "hidden": translate("PartsDB", "Hidden"),
            "is_key": translate("PartsDB", "Key value"),
            "auto_si": translate("PartsDB", "Auto SI"),
            "sort": translate("PartsDB", "Sortable"),
            "align": translate("PartsDB", "Alignment")}


def importProgressTexts(window, installing=False, tracking=False):
    """Apply progress title, operation label and cancellation availability.

    @param window [QWidget] Initialized window exposing the widgets required by this text function.
    @param installing [bool] True disables cancellation and displays plugin installation captions.
    @return [None] Updated captions or completed maintenance operation."""
    window.setWindowTitle(translate('Orders', 'Track delivery') if tracking else
                          translate('PluginWorkflow', 'Install plugin') if installing
                          else translate('PluginWorkflow', 'Import project'))
    window.setLabelText(translate('Orders', 'Checking shipment...') if tracking else
                        translate('PluginWorkflow', 'Preparing plugin environment...') if installing
                        else translate('PluginWorkflow', 'Reading project...'))
    if installing:
        window.setCancelButton(None)
    else:
        window.setCancelButtonText(translate('PluginWorkflow', 'Cancel'))


def componentHeaders():
    """Build localized imported-component column captions.

    @return [list[str]] Requested translated values or collected metadata."""
    return [translate('PluginWorkflow', 'Reference'), translate('PluginWorkflow', 'Kind'),
            translate('PluginWorkflow', 'Value'), translate('PluginWorkflow', 'Footprint'),
            translate('PluginWorkflow', 'In BOM'), translate('PluginWorkflow', 'On board'),
            translate('PluginWorkflow', 'DNP')]


def projectOrderedStatusText():
    """Translate the ordered-position status. @return [str] Localized Ordered caption."""
    return translate('ProjectParts', 'Ordered')


def projectComponentHeaders():
    """Build localized grouped project columns.

    @return [list[str]] Status, part properties, quantity, assembly flags and description captions.
    """
    return [translate('PluginWorkflow', 'Status')] + componentHeaders()[:4] + [translate('PluginWorkflow', 'Quantity'),
        translate('PluginWorkflow', 'On board'), translate('PluginWorkflow', 'DNP'),
        translate('PartsDB', 'Description')]


def importPreviewTexts(window):
    """Apply preview captions and change labels without modifying the import result.

    @param window [QWidget] Initialized window exposing the widgets required by this text function.
    @return [None] Updated captions or completed maintenance operation."""
    from PyQt6.QtWidgets import QDialogButtonBox, QTableWidgetItem
    ui, project, changes = window.ui, window.project, window.changes
    window.setWindowTitle(translate('PluginWorkflow', 'Import preview'))
    ui.summary.setText(translate('PluginWorkflow', '{}: {} components. Added: {}; changed: {}; removed: {}.').format(
        project.name, len(window.components), len(changes.added), len(changes.changed), len(changes.removed)))
    ui.table.setHorizontalHeaderLabels([translate('PluginWorkflow', 'Change'), *componentHeaders()[:4],
                                       translate('PluginWorkflow', 'Quantity'), translate('PluginWorkflow', 'DNP')])
    for row, component in enumerate(window.components):
        reference = component['reference']
        state = (translate('PluginWorkflow', 'Added') if reference in changes.added else
                 translate('PluginWorkflow', 'Changed') if reference in changes.changed else
                 translate('PluginWorkflow', 'Unchanged'))
        values = [state, reference, component['kind'], component['value_raw'], component['footprint'] or '',
                  str(component['quantity']), str(component['dnp'])]
        for column, value in enumerate(values):
            ui.table.setItem(row, column, QTableWidgetItem(value))
    for row, reference in enumerate(changes.removed, start=len(window.components)):
        for column, value in enumerate([translate('PluginWorkflow', 'Removed'), reference, '', '', '', '', '']):
            ui.table.setItem(row, column, QTableWidgetItem(value))
    ui.buttons.button(QDialogButtonBox.StandardButton.Save).setText(translate('PluginWorkflow', 'Save'))
    ui.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(translate('PluginWorkflow', 'Cancel'))


def projectMatchTexts(link, clear):
    """Apply localized link and clear captions to component context-menu actions.

    @param link [QAction] Action linking a project component to the selected stock part.
    @param clear [QAction] Action clearing the selected component stock match.
    @return [None] Updated captions or completed maintenance operation."""
    link.setText(translate('PluginWorkflow', 'Link selected stock part'))
    clear.setText(translate('PluginWorkflow', 'Clear stock match'))


def pluginLogsTexts(window):
    """Apply the log window title and localized empty-state text.

    @param window [QWidget] Initialized window exposing the widgets required by this text function.
    @return [None] Updated captions or completed maintenance operation."""
    window.setWindowTitle(translate('PluginWorkflow', 'Plugin logs'))
    if not window.logText:
        window.text.setPlainText(translate('PluginWorkflow', 'No log entries'))


def pluginTypeText(plugin_type):
    """Translate a known functional plugin type, retaining unknown type IDs.

    @param plugin_type [str] Functional plugin type ID from validated metadata.
    @return [str] Requested translated values or collected metadata."""
    from ElPartsPluginApi.constants import (
        PLUGIN_TYPE_IMPORT, PLUGIN_TYPE_PARTS_ORDER, PLUGIN_TYPE_SHIPMENT_TRACKING,
    )
    names = {
        PLUGIN_TYPE_IMPORT: translate('PluginWorkflow', 'Project import'),
        PLUGIN_TYPE_PARTS_ORDER: translate('PluginWorkflow', 'Parts ordering'),
        PLUGIN_TYPE_SHIPMENT_TRACKING: translate('PluginWorkflow', 'Shipment tracking'),
    }
    return names.get(plugin_type, plugin_type)


def sectionDialogTexts(window):
    """Apply section editor captions and standard acceptance/cancellation texts.

    @param window [QWidget] Initialized window exposing the widgets required by this text function.
    @return [None] Updated captions or completed maintenance operation."""
    window.setWindowTitle(translate('PartsDB', 'Section'))
    window.nameLabel.setText(translate('PartsDB', 'Section name:'))
    window.typeLabel.setText(translate('PartsDB', 'Basic type:'))
    dialogButtonTexts(window.buttons)


def partValuesDialogTexts(window):
    """Apply key-input captions and preserve custom database header titles.

    @param window [QWidget] Initialized window exposing the widgets required by this text function.
    @return [None] Updated captions or completed maintenance operation."""
    from ElTranslations import defaultHeaderText
    window.setWindowTitle(translate('PartsDB', 'Add part'))
    window.prompt.setText(translate('PartsDB', 'Enter part nominal'))
    dialogButtonTexts(window.buttons)
    for header in window.headers:
        field = header['field_name']
        window.labels[field].setText(defaultHeaderText(header, field))


def unitsDialogTexts(window):
    """Apply localized reference editor captions, column headers and button texts.

    @param window [UnitsDialog] Initialized dialog with unit/type models and generated widgets.
    @return [None] No value is returned."""
    from PyQt6.QtWidgets import QDialogButtonBox
    ui = window.ui
    window.setWindowTitle(translate('UnitsDialog', 'Units and basic types'))
    edit, copy, paste = editMenuTexts()
    window.editMenu.setTitle(edit)
    window.copyAction.setText(copy)
    window.pasteAction.setText(paste)
    ui.add_type_cmd.setText(translate('UnitsDialog', 'Add type'))
    ui.del_type_cmd.setText(translate('UnitsDialog', 'Delete type'))
    ui.add_unit_cmd.setText(translate('UnitsDialog', 'Add unit'))
    ui.del_unit_cmd.setText(translate('UnitsDialog', 'Delete unit'))
    ui.tabWidget.setTabText(ui.tabWidget.indexOf(ui.types_frame), translate('UnitsDialog', 'Basic component types'))
    ui.tabWidget.setTabText(ui.tabWidget.indexOf(ui.units_frame), translate('UnitsDialog', 'SI units'))
    window.unitsModel.setHorizontalHeaderLabels([
        translate('UnitsDialog', 'ID'), translate('UnitsDialog', 'Name (English)'),
        translate('UnitsDialog', 'Name (Russian)'), translate('UnitsDialog', 'Marker (English)'),
        translate('UnitsDialog', 'Marker (Russian)'), translate('UnitsDialog', 'Multiplier'),
        translate('UnitsDialog', 'Base SI unit'), translate('UnitsDialog', 'Aliases')])
    window.typesModel.setHorizontalHeaderLabels([
        translate('UnitsDialog', 'ID'), translate('UnitsDialog', 'Name'),
        translate('UnitsDialog', 'Designator'), translate('UnitsDialog', 'Icon'),
        translate('UnitsDialog', 'Base SI unit'), translate('UnitsDialog', 'Alias of')])
    ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok).setText(translate('UnitsDialog', 'Save'))
    ui.buttonBox.button(QDialogButtonBox.StandardButton.Cancel).setText(translate('UnitsDialog', 'Cancel'))


def unitsDialogErrorText(message):
    """Translate known reference validation failures and retain unknown diagnostics.

    @param message [str] Data-layer validation or database error text.
    @return [str] Localized known message, otherwise the original diagnostic."""
    messages = {
        'An SI alias must reference an existing or pending unit': translate('UnitsDialog', 'An SI alias must reference an existing or pending unit'),
        'SI aliases must be a list of nonempty spellings': translate('UnitsDialog', 'SI aliases must be a list of nonempty spellings'),
        'An alias must reference another existing non-alias type': translate('UnitsDialog', 'An alias must reference another existing non-alias type'),
        'A base unit must not reference another unit': translate('UnitsDialog', 'A base unit must not reference another unit'),
        'Select an existing base unit with multiplier 1 for each prefixed unit': translate('UnitsDialog', 'Select an existing base unit with multiplier 1 for each prefixed unit'),
        'A basic type may reference only a base unit with multiplier 1': translate('UnitsDialog', 'A basic type may reference only a base unit with multiplier 1'),
        'Unit names and markers must not be empty': translate('UnitsDialog', 'Unit names and markers must not be empty'),
        'English unit names and markers must use ASCII characters': translate('UnitsDialog', 'English unit names and markers must use ASCII characters'),
        'The multiplier must be a finite number greater than zero': translate('UnitsDialog', 'The multiplier must be a finite number greater than zero'),
        'Basic type names must not be empty': translate('UnitsDialog', 'Basic type names must not be empty'),
        'Reference data changed; reopen the dialog': translate('UnitsDialog', 'Reference data changed; reopen the dialog'),
        'Cannot delete a basic type used by the catalog or its default type': translate('UnitsDialog', 'Cannot delete a basic type used by the catalog or its default type'),
    }
    return messages.get(message, message)


def dialogButtonTexts(buttons):
    """Apply localized standard acceptance/cancellation captions for handwritten dialogs.

    @param buttons [QDialogButtonBox] Existing button box; absent button kinds are ignored.
    @return [None] Update only the existing standard button captions.
    """
    from PyQt6.QtWidgets import QDialogButtonBox
    for kind, text in ((QDialogButtonBox.StandardButton.Ok, translate('DialogButtons', 'OK')),
                       (QDialogButtonBox.StandardButton.Cancel, translate('DialogButtons', 'Cancel'))):
        button = buttons.button(kind)
        if button is not None:
            button.setText(text)


def matchingLogTexts(window):
    """Translate the progress window while preserving its collected plain-text log.

    @param window [MatchingLogDialog] Initialized progress dialog.
    @return [None] Set captions and standard controls.
    """
    from PyQt6.QtWidgets import QDialogButtonBox
    window.setWindowTitle(translate('MatchingLog', 'Component matching'))
    window.ui.label.setText(translate('MatchingLog', 'Log:'))
    window.ui.buttonBox.button(QDialogButtonBox.StandardButton.Save).setText(translate('PluginWorkflow', 'Save'))
    window.ui.buttonBox.button(QDialogButtonBox.StandardButton.Cancel).setText(translate('PluginWorkflow', 'Cancel'))


def iconDropErrorText(message):
    """Translate the shared icon-save error shown by an owning form.

    @param message [str] Original decoding or filesystem error diagnostic.
    @return [str] Localized error caption and diagnostic.
    """
    return translate('PartsDB', "Can't save the icon: {}").format(message)


def iconDefaultTooltipText():
    """Describe a catalog fallback icon in the current language.

    @return [str] Tooltip for a stock card without its own picture.
    """
    return translate('PartsDB', 'No picture: default icon for the section')


def iconMissingTooltipText(path):
    """Describe an unavailable icon without inserting unescaped markup.

    @param path [str] Image path displayed in the tooltip.
    @return [str] Localized HTML tooltip with an escaped image filename.
    """
    from html import escape
    return translate('PartsDB', 'Image not found:<br>{}').format(escape(path))


def projectSelectorTexts():
    """Return localized selection warnings and the replacement question for project linking.

    @return [tuple[str, str, str]] Dialog title, missing-selection warning and replacement prompt.
    """
    return (translate('ProjectSelector', 'Stock match'),
            translate('ProjectSelector', 'First select a project component and a catalog part.'),
            translate('ProjectSelector', 'This component already has matches. Replace the match?'))


def matchingSaveErrorTexts(message):
    """Format the error shown when a matching pass cannot be persisted.

    @param message [str] Diagnostic text from the data layer.
    @return [tuple[str, str]] Localized title and message.
    """
    return (translate('MatchingLog', 'Could not save matches'),
            translate('MatchingLog', 'Matches were not saved. Run matching again if the project or database changed.\n{}').format(message))


def projectIgnoreTexts(ignored):
    """Translate local ignore controls. @param ignored [bool] Current exclusion state.

    @return [tuple[str,str]] Context action and ignored status caption.
    """
    return (translate('ProjectSelector', 'Do not ignore') if ignored else translate('ProjectSelector', 'Ignore'),
            translate('ProjectSelector', 'Ignored'))


def projectIgnoreErrorTexts(message):
    """Format ignore-update errors. @param message [str] Diagnostic. @return [tuple[str,str]] Title and message."""
    return translate('ProjectSelector', 'Could not change ignore state'), str(message)


def projectImportDateText(value, locale=None):
    """Display a stored ISO import timestamp as a readable local date and time.

    @param value [str, None] ISO 8601 source value; absent values display the empty-date marker.
    @param locale [QLocale, None] Active interface locale; None uses the system locale.
    @return [str] Localized short date/time, or unchanged legacy text when it cannot be parsed.
    """
    from PyQt6.QtCore import QDateTime, QLocale, Qt
    if not value or value == '--':
        return '--'
    timestamp = QDateTime.fromString(value, Qt.DateFormat.ISODateWithMs)
    if not timestamp.isValid():
        timestamp = QDateTime.fromString(value, Qt.DateFormat.ISODate)
    if not timestamp.isValid():
        return value
    return (locale or QLocale.system()).toString(timestamp.toLocalTime(), QLocale.FormatType.ShortFormat)


def projectReservationStatusText(reserved):
    """Translate the persisted project reservation state.

    @param reserved [bool] True when project requirements are reserved.
    @return [str] Localized Reserved or Not reserved caption.
    """
    return (translate('ProjectSelector', 'Reserved') if reserved
            else translate('ProjectSelector', 'Not reserved'))


def orderedProjectPartHeaders():
    """Translate ordered project positions. @return [list[str]] Keys, quantity, designators and description."""
    return [translate('Orders', 'Part / Model'), translate('Orders', 'Value'),
            translate('Orders', 'Footprint'), translate('PluginWorkflow', 'Quantity'),
            translate('PluginWorkflow', 'Reference'), translate('PartsDB', 'Description')]


def projectStockStatusText(found, shortage):
    """Translate stock matching states for the project component model.

    @param found [bool] Confirmed catalog link; shortage [int, None] Current missing quantity.
    @return [str] Found, Not Found or Not enough.
    """
    return (translate('ProjectParts', 'Not Found') if not found else
            translate('ProjectParts', 'Not enough') if shortage else translate('ProjectParts', 'Found'))


def projectReservedStatusText():
    """Translate the reserved-position status.

    @return [str] Localized Reserved caption.
    """
    return translate('ProjectParts', 'Reserved')


def projectComponentReservationText(reserved):
    """Name the per-position context action. @param reserved [bool] Current row membership.

    @return [str] Localized reserve/release command for one position.
    """
    return translate('ProjectSelector', 'Release reservation') if reserved else translate('ProjectSelector', 'Reserve part')


def projectReservationErrorTexts(message):
    """Format reservation failures. @param message [str] Diagnostic. @return [tuple[str, str]] Title and details."""
    return translate('ProjectSelector', 'Reservation error'), str(message)


def projectNotUsedStatusText():
    """Translate unused positions. @return [str] Localized Not Used caption."""
    return translate('ProjectParts', 'Not Used')


def projectBooleanText(value):
    """Translate a project-table boolean without changing its stored value.

    @param value [bool] Raw flag. @return [str] Localized Yes or No.
    """
    return translate('ProjectParts', 'Yes') if value else translate('ProjectParts', 'No')


def projectCandidateStatusText(count):
    """Translate the unsaved-candidate count. @param count [int] Nonnegative count. @return [str] Caption."""
    return translate('PluginWorkflow', 'Candidates: {}').format(count)


def projectClearDnpText():
    """Name the manual DNP removal command. @return [str] Localized menu caption."""
    return translate('ProjectSelector', 'Clear DNP')


def projectDnpErrorTexts(message):
    """Format manual DNP failures. @param message [str]. @return [tuple[str, str]] Title and diagnostic."""
    return translate('ProjectSelector', 'Could not change DNP'), str(message)


def projectReleaseAllReservationsText():
    """Name the project-wide release action. @return [str] Localized menu caption."""
    return translate('ProjectSelector', 'Release project reservations')


def orderStockWarningTexts():
    """Warn before creating an order for a linked part already present in stock.

    @return [tuple[str, str]] Localized warning title and confirmation question.
    """
    return (translate('Orders', 'Part already in stock'),
            translate('Orders', 'This part is already in stock. Continue creating an order?'))


def orderPropertyHeaders():
    """Return the order property table titles. @return [list[str]] Field name and value."""
    return [translate('PartsDB', 'Field'), translate('Orders', 'Value')]


def orderSectionText():
    """Name the editable section row. @return [str] Localized section label."""
    return translate('Orders', 'Section')


def marketsDialogTexts(window):
    """Translate shop editor captions without changing input or selection.

    @param window [MarketsDialog] Initialized shop editor with generated ui widgets.
    @return [None] Update visible labels for the current language.
    """
    window.setWindowTitle(translate('MarketsDialog', 'Shops'))
    ui = window.ui
    ui.label.setText(translate('MarketsDialog', 'Name'))
    ui.label_2.setText(translate('MarketsDialog', 'Website URL'))
    ui.label_3.setText(translate('MarketsDialog', 'Description'))
    ui.label_4.setText(translate('MarketsDialog', 'Order page URL'))
    ui.label_5.setText(translate('MarketsDialog', 'Browser path'))
    ui.label_6.setText(translate('MarketsDialog', 'Browser parameters'))
    ui.label_7.setText(translate('MarketsDialog', 'Type'))
    ui.plugin_lbl.setText(translate('MarketsDialog', 'Use plugin'))
    selected_type = ui.m_type.currentData()
    blocked = ui.m_type.blockSignals(True)
    ui.m_type.clear()
    for key, caption in marketTypeTexts().items():
        ui.m_type.addItem(caption, key)
    ui.m_type.setCurrentIndex(max(0, ui.m_type.findData(selected_type)))
    ui.m_type.blockSignals(blocked)
    ui.browser_path_cmd.setToolTip(translate('MarketsDialog', 'Select browser'))
    ui.browser_params.setToolTip(translate('MarketsDialog', 'Use {url} for the order page URL. Quote arguments containing spaces.'))
    ui.m_order_url.setToolTip(translate('MarketsDialog', 'Use {order_id} for the order number; {order_id:s/ //} removes spaces.'))
    from PyQt6.QtWidgets import QDialogButtonBox
    close_button = ui.buttonBox.button(QDialogButtonBox.StandardButton.Close)
    if close_button is not None:
        close_button.setText(translate('MarketsDialog', 'Close'))
    ui.add_cmd.setText(translate('MarketsDialog', 'Add shop'))
    ui.remove_cmd.setText(translate('MarketsDialog', 'Remove'))
    ui.save_cmd.setText(translate('MarketsDialog', 'Save'))
    ui.add_cmd.setToolTip(translate('MarketsDialog', 'Clear fields to enter a new shop'))
    ui.save_cmd.setToolTip(translate('MarketsDialog', 'Save the new or selected shop'))
    ui.buttonBox.setToolTip(translate('MarketsDialog', 'Save and Remove apply immediately'))
    dialogButtonTexts(ui.buttonBox)


def marketsDialogErrorText(message):
    """Translate known shop validation errors and preserve database diagnostics.

    @param message [str] Validation or database exception text.
    @return [str] Localized error suitable for a message box.
    """
    return {
        'Market name must not be empty': translate('MarketsDialog', 'Market name must not be empty'),
        'Market no longer exists': translate('MarketsDialog', 'Market no longer exists'),
        'Unknown shop type': translate('MarketsDialog', 'Unknown shop type'),
    }.get(message, message)


def orderDialogTexts(window):
    """Translate the form for a shop order.

    @param window [OrderDialog] Initialized shop, number and quantity form.
    @return [None] Update captions without changing input.
    """
    window.setWindowTitle(translate('Orders', 'New order'))
    window.ui.marketLabel.setText(translate('Orders', 'Shop'))
    window.ui.numberLabel.setText(translate('Orders', 'Order number'))
    window.ui.quantityLabel.setText(orderQuantityText())
    window.ui.descriptionLabel.setText(orderDescriptionText())
    window.ui.hint.setText(translate('Orders', 'Add a shop in Setup → Shops before creating an order.'))
    dialogButtonTexts(window.ui.buttons)


def manualOrderDialogTexts(window):
    """Translate the manual order form and its current catalog key labels.

    @param window [ManualOrderDialog] Initialized section and order form.
    @return [None] Preserve current selections and input.
    """
    from ElTranslations import defaultHeaderText
    ui = window.ui
    window.setWindowTitle(translate('Orders', 'New order'))
    ui.label.setText(orderSectionText())
    ui.label_4.setText(translate('Orders', 'Shop'))
    ui.label_3.setText(translate('Orders', 'Order number'))
    ui.descriptionLabel.setText(orderDescriptionText())
    ui.shop_name.setToolTip(translate('Orders', 'Add a shop in Setup → Shops before creating an order.')
                            if not ui.shop_name.count() else '')
    dialogButtonTexts(ui.buttonBox)
    for header in window.headers:
        field = header['field_name']
        window.labels[field].setText(defaultHeaderText(header, field))


def orderHeaders():
    """Return every public order column, omitting internal record and shop IDs.

    @return [tuple[str]] Shop, external number, quantity, status and creation date captions.
    """
    return (translate('Orders', 'Shop'), translate('Orders', 'Order number'),
            orderQuantityText(),
            translate('Orders', 'Status'), translate('Orders', 'Created at'), orderDescriptionText())


def orderDescriptionText(detail=False):
    """Return the caption for the order-level description.

    @param detail [bool] Distinguish the order description from the catalog description in details.
    @return [str] Localized description label.
    """
    return translate('Orders', 'Order description') if detail else translate('Orders', 'Description')


def linkOrderText():
    """Return the project context-menu action for choosing an existing order.

    @return [str] Localized action caption.
    """
    return translate('Orders', 'Link to existing order')


def linkOrderDialogTexts(window):
    """Apply the existing-order chooser's captions.

    @param window [LinkOrderDialog] Initialized chooser.
    @return [None] Update the title, label and buttons.
    """
    window.setWindowTitle(linkOrderText())
    window.ui.label.setText(translate('Orders', 'Order'))
    dialogButtonTexts(window.ui.buttons)


def orderQuantityText():
    """Name the total order quantity. @return [str] Localized quantity caption."""
    return translate('Orders', 'Order quantity')


def orderTrackingNumberText():
    """Return the localized tracking number caption.

    @return [str] Caption for the editable order property.
    """
    return translate('Orders', 'Tracking number')


def orderStatusText(status):
    """Translate persisted order status keys.

    @param status [str] Stored lifecycle status.
    @return [str] Localized known status or the original unknown status.
    """
    from ElConstants import ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_CANCEL, ORDER_STATUS_COMPLETED
    return {ORDER_STATUS_IN_PROGRESS: translate('Orders', 'In progress'),
            ORDER_STATUS_CANCEL: translate('Orders', 'Cancel'),
            ORDER_STATUS_COMPLETED: translate('Orders', 'Completed')}.get(status, status)


def orderCompletionTexts():
    """Translate delivery/cancellation choices. @return [tuple[str]] Title, prompt and three buttons."""
    return (translate('Orders', 'Complete order'),
            translate('Orders', 'Was the order delivered or revoked/deleted?'),
            translate('Orders', 'Delivered'), translate('Orders', 'Revoked / deleted'),
            translate('Orders', 'Back'))


def orderErrorText(message):
    """Translate order validation failures while preserving database diagnostics.

    @param message [str] Validation or persistence error text.
    @return [str] Localized message suitable for the form.
    """
    return {'Select an existing shop': translate('Orders', 'Select an existing shop'),
            'Order is already closed': translate('Orders', 'Order is already closed'),
            'Order changed; refresh the list': translate('Orders', 'Order changed; refresh the list'),
            'Order no longer exists': translate('Orders', 'Order no longer exists'),
            'Select an eligible project part.': translate('Orders', 'Select an eligible project part.'),
            'The order is linked to a different catalog part.': translate('Orders', 'The order is linked to a different catalog part.'),
            'Select a catalog section': translate('Orders', 'Select a catalog section.'),
            'Key field values are required.': translate('Orders', 'Fill in all key fields.'),
            'Order quantity must be a positive integer': translate('Orders', 'Order quantity must be a positive integer'),
            'Order number must not be empty': translate('Orders', 'Order number must not be empty')}.get(message, message)


def orderDeliveryIdText():
    """Name the reusable delivery card URL. @return [str] Localized label."""
    return translate('Orders', 'Delivery ID')


def orderDeliveryServiceText():
    """Name the delivery service in order details. @return [str] Localized label."""
    return translate('Orders', 'Delivery service')


def orderTrackingTexts():
    """Return shipment lookup labels. @return [tuple[str]] Title, unassigned service, unavailable message and unavailable caption."""
    return (translate('Orders', 'Track delivery'), translate('Orders', 'None'),
            translate('Orders', 'This delivery service has no enabled tracking plugin.'),
            translate('Orders', 'Unavailable'))


def trackingBrowserPathWarningText():
    """Explain where to set the tracking browser. @return [str] Localized warning."""
    return translate('Orders', 'The browser path is empty. Set it in Settings → Plugins → Magnit Delivery → Application path.')


def marketTypeTexts():
    """Return localized shop categories with stable persistence keys.

    @return [dict[str, str]] shop and delivery category names.
    """
    from ElConstants import MARKET_TYPE_SHOP, MARKET_TYPE_DELIVERY
    return {MARKET_TYPE_SHOP: translate('MarketsDialog', 'Shop'),
            MARKET_TYPE_DELIVERY: translate('MarketsDialog', 'Delivery')}


def orderOpenErrorText(message):
    """Translate missing configuration and browser launch diagnostics.

    @param message [str] Configuration, template or launch error.
    @return [str] Localized known error, or the original parser/regex diagnostic.
    """
    return {
        'Configure the browser in Setup → Shops': translate('Orders', 'Configure the browser in Setup → Shops'),
        'Configure the order URL in Setup → Shops': translate('Orders', 'Configure the order URL in Setup → Shops'),
        'The order shop no longer exists': translate('Orders', 'The order shop no longer exists'),
        'Browser application bundle does not exist': translate('Orders', 'Browser application bundle does not exist'),
        'Browser application bundle has no executable': translate('Orders', 'Browser application bundle has no executable'),
        'Could not start the browser': translate('Orders', 'Could not start the browser'),
    }.get(message, message)
