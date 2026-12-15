"""Dialog for adding, editing and deleting shop links."""
from PyQt6.QtCore import Qt, QModelIndex
from PyQt6.QtGui import QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QAbstractItemView, QDialog, QMessageBox, QFileDialog, QDialogButtonBox

from pathlib import Path

import ElCommon
from ElConstants import (CONFIG_BROWSER_PATH, CONFIG_BROWSER_PARAMS, DEFAULT_BROWSER_PARAMS,
                         MARKET_TYPE_SHOP, MARKET_TYPE_DELIVERY)
from ElPartsPluginApi import PLUGIN_TYPE_PARTS_ORDER, PLUGIN_TYPE_SHIPMENT_TRACKING
from ElPartsPluginApi.importers import PluginError
from ElData.ElDBDataMarkets import MarketsDataStore
from ElMarketsWnd import Ui_Dialog
from ElTranslations import TranslatedDialogMixin, translate
from ElWindowTexts import marketsDialogTexts, marketsDialogErrorText

logger = ElCommon.setLogger(__name__)


class MarketsDialog(TranslatedDialogMixin, QDialog):
    """Prepare new shops with Add and persist new or edited shops with Save.

    @attr store [MarketsDataStore] Borrowed database access.
    @attr ui [Ui_Dialog] Generated form and its editing widgets.
    @attr config [ElConfig, None] Global application preferences, separate from shop records.
    @attr model [QStandardItemModel] Shop names with hidden ID and details in UserRole.
    """

    def __init__(self, database, parent=None, config=None):
        """Load the directory and connect editing actions.

        @param database [DBScheme, sqlite3.Connection] Active database.
        @param parent [QWidget, None] Optional dialog owner.
        @param config [ElConfig, None] Preferences; defaults to the owner configuration.
        @return [None] Initialize and select the first shop when available.
        """
        super().__init__(parent)
        self.store = MarketsDataStore(database)
        self.plugin_manager = getattr(getattr(parent, "projectImports", None), "manager", None)
        self.config = config if config is not None else getattr(parent, 'config', None)
        self.ui = Ui_Dialog()
        self.ui.setupUi(self)
        path = self.config.get_value(CONFIG_BROWSER_PATH) if self.config is not None else None
        params = self.config.get_value(CONFIG_BROWSER_PARAMS) if self.config is not None else None
        self.ui.browser_path.setText(path or '')
        self.ui.browser_params.setText(DEFAULT_BROWSER_PARAMS if params is None else params)
        self.ui.browser_path_cmd.clicked.connect(self.chooseBrowser)
        self.ui.browser_path.editingFinished.connect(self.saveBrowserSettings)
        self.ui.browser_params.editingFinished.connect(self.saveBrowserSettings)
        self.model = QStandardItemModel(self)
        self.ui.m_list.setModel(self.model)
        self.ui.m_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ui.m_descr.setAcceptRichText(False)
        self.ui.m_list.selectionModel().currentChanged.connect(self.selectMarket)
        self.ui.add_cmd.clicked.connect(self.addMarket)
        self.ui.remove_cmd.clicked.connect(self.removeMarket)
        self.ui.save_cmd.clicked.connect(self.saveMarket)
        self.ui.save_cmd.setAutoDefault(False)
        self.ui.m_type.currentIndexChanged.connect(lambda: self.reloadPlugins())
        self.retranslate()
        logger.debug('Opening markets dialog')
        self.reloadMarkets()

    def retranslate(self):
        """Refresh captions without changing edited fields.

        @return [None] Apply the active language.
        """
        selected_plugin = self.ui.plugin_select.currentData()
        marketsDialogTexts(self)
        self.reloadPlugins(selected_plugin)

    def reloadPlugins(self, selected_plugin=None):
        """Show enabled plugins for the current market type.

        @param selected_plugin [str, None] Manifest ID to restore if available.
        """
        selector = self.ui.plugin_select
        selector.clear()
        selector.addItem(translate('MarketsDialog', 'None'), None)
        plugin_type = (PLUGIN_TYPE_SHIPMENT_TRACKING if self.ui.m_type.currentData() == MARKET_TYPE_DELIVERY
                       else PLUGIN_TYPE_PARTS_ORDER)
        try:
            plugins = self.plugin_manager.list_plugins() if self.plugin_manager is not None else []
        except (PluginError, OSError):
            logger.exception('Could not load market plugins')
            plugins = []
        for plugin in plugins:
            if plugin.enabled and plugin.manifest.plugin_type == plugin_type:
                selector.addItem(plugin.manifest.name, plugin.manifest.id)
        selector.setCurrentIndex(max(0, selector.findData(selected_plugin)))
        logger.debug('Market plugins loaded: type=%s count=%s', plugin_type, selector.count() - 1)

    def reloadMarkets(self, selected_id=None):
        """Reload persisted shops and restore selection by hidden ID.

        @param selected_id [int, None] Preferred shop; None selects the first row.
        @return [None] Clear fields if no shops remain.
        """
        rows = self.store.markets(include_plugins=True)
        self.model.clear()
        selected_row = 0
        for row, record in enumerate(rows):
            item = QStandardItem(record[1])
            item.setEditable(False)
            item.setData(record, Qt.ItemDataRole.UserRole)
            self.model.appendRow(item)
            if record[0] == selected_id:
                selected_row = row
        index = self.model.index(selected_row, 0)
        self.ui.m_list.setCurrentIndex(index)
        self.selectMarket(index)
        logger.debug('Markets list refreshed: count=%s selected_id=%s', len(rows), selected_id)

    def selectMarket(self, current, previous=QModelIndex()):
        """Fill the editing fields from the selected saved shop.

        @param current [QModelIndex] Selected list row, optionally invalid.
        @param previous [QModelIndex] Previous row supplied by Qt; unused.
        @return [None] Populate or clear fields and update command availability.
        """
        record = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        self.ui.m_name.setText(record[1] if record else '')
        self.ui.m_url.setText(record[2] if record else '')
        self.ui.m_descr.setPlainText(record[3] if record else '')
        self.ui.m_type.setCurrentIndex(max(0, self.ui.m_type.findData(record[4] if record else MARKET_TYPE_SHOP)))
        self.reloadPlugins(record[6] if record else None)
        self.ui.m_order_url.setText(record[5] if record else '')
        self.ui.save_cmd.setEnabled(True)
        self.ui.remove_cmd.setEnabled(record is not None)
        logger.debug('Market selected: id=%s', record[0] if record else None)

    def addMarket(self):
        """Clear selection and fields to prepare a new unsaved shop.

        @return [None] Focus the name field without writing to the database.
        """
        logger.debug('Preparing a new market: clearing selection and editing fields')
        self.ui.m_list.clearSelection()
        self.ui.m_list.setCurrentIndex(QModelIndex())
        self.selectMarket(QModelIndex())
        self.ui.m_name.setFocus()

    def saveMarket(self):
        """Save the selected shop or create one when selection is empty.

        @return [None] Keep invalid input available for correction.
        """
        record = self.ui.m_list.currentIndex().data(Qt.ItemDataRole.UserRole)
        market_id = record[0] if record else None
        logger.debug('Saving market editor: id=%s new=%s', market_id, market_id is None)
        self.persistMarket(market_id)

    def persistMarket(self, market_id):
        """Save the editor and select the persisted record.

        @param market_id [int, None] Update target, or None for a new shop.
        @return [None] Report errors while preserving edited fields.
        """
        try:
            saved_id = self.store.save(market_id, self.ui.m_name.text(), self.ui.m_url.text(),
                                       self.ui.m_descr.toPlainText(), self.ui.m_type.currentData(),
                                       self.ui.m_order_url.text(), self.ui.plugin_select.currentData())
            self.reloadMarkets(saved_id)
        except Exception as exc:
            logger.exception('Cannot persist market from dialog: id=%s', market_id)
            QMessageBox.critical(self, translate('MarketsDialog', 'Cannot save shop'),
                                 marketsDialogErrorText(str(exc)))

    def removeMarket(self):
        """Delete the selected shop only after explicit confirmation.

        @return [None] Preserve the selection on cancellation or database error.
        """
        record = self.ui.m_list.currentIndex().data(Qt.ItemDataRole.UserRole)
        if not record:
            logger.debug('Market removal skipped: no selection')
            return
        answer = QMessageBox.question(self, translate('MarketsDialog', 'Delete shop'),
                                      translate('MarketsDialog', 'Delete shop "{}"?').format(record[1]),
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            logger.debug('Market removal cancelled: id=%s', record[0])
            return
        try:
            self.store.delete(record[0])
            self.reloadMarkets()
        except Exception as exc:
            logger.exception('Cannot remove market from dialog: id=%s', record[0])
            QMessageBox.critical(self, translate('MarketsDialog', 'Cannot delete shop'),
                                 marketsDialogErrorText(str(exc)))

    def chooseBrowser(self):
        """Choose a browser application and persist its path in global preferences.

        @return [None] Preserve the configured path when the chooser is cancelled.
        """
        logger.debug('Choosing browser application')
        filename, _ = QFileDialog.getOpenFileName(self, translate('MarketsDialog', 'Select browser'),
                                                 self.ui.browser_path.text() or str(Path.home()))
        if not filename:
            logger.debug('Browser selection cancelled')
            return
        self.ui.browser_path.setText(filename)
        self.saveBrowserSettings()

    def saveBrowserSettings(self):
        """Persist global browser settings independently of shop selection and Save.

        @return [bool] False when writing fails; keep entered text for correction.
        """
        if self.config is None:
            logger.debug('Browser settings not saved: no configuration supplied')
            return True
        try:
            self.config.set_value(CONFIG_BROWSER_PATH, self.ui.browser_path.text().strip())
            self.config.set_value(CONFIG_BROWSER_PARAMS, self.ui.browser_params.text())
            self.config.save()
        except Exception as exc:
            logger.exception('Cannot save browser preferences')
            QMessageBox.critical(self, translate('MarketsDialog', 'Cannot save browser settings'), str(exc))
            return False
        logger.debug('Browser preferences saved: path=%s', self.ui.browser_path.text())
        return True

    def accept(self):
        """Flush browser preferences when accepting the editor.

        @return [None] Keep the dialog open if writing preferences fails.
        """
        if self.saveBrowserSettings():
            super().accept()

    def reject(self):
        """Flush browser preferences when closing the editor or pressing Escape.

        @return [None] Keep the dialog open if writing preferences fails.
        """
        if self.saveBrowserSettings():
            super().reject()
