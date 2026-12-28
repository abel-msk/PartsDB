"""Manual project matching and reusable section pickers use disposable databases."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import Qt, QRect
from PyQt6.QtGui import QImage, QPainter, QColor
from PyQt6.QtWidgets import QMessageBox, QStyleOptionViewItem, QComboBox
from ElConfig import ElConfig
from ElConstants import PROJECT_MATCH_STATUS_COLUMN, PROJECT_ORDERED_ROLE, PROJECT_MATCHED_COLOR, PROJECT_ORDERED_COLOR
from ElData.ElDBScheme import DBFactory, ELEMENT_FLD_NAMES
from ElHdrEditDialog import HeaderEditDialog
from ElMainWindow import MainWindow
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject, Nominal
from ElPluginMgr.repository import ProjectRepository
from tests.qt_support import application

app = application()


class ProjectSelectorTests(unittest.TestCase):
    """Exercise sidebar state, confirmed links, vetoes and width persistence.

    @attr factory [DBFactory] Disposable catalog factory.
    @attr window [MainWindow] Complete application using a temporary configuration.
    """

    def setUp(self):
        """Create two catalog cards, a nested section and an imported position."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.factory = DBFactory(str(self.root / 'catalog.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.section = self.factory.appendType('Root', None, 3)
        self.child = self.factory.appendType('Child', self.section, 3)
        headers = self.child.refreshHeaders()
        for field in ('part_num', 'value', 'units', 'description'):
            header = headers[field]
            header['hidden'] = field == 'description'
            header['is_key'] = field in ('part_num', 'value')
            header['position'] = ('part_num', 'value', 'units', 'description').index(field)
            header.save()
        self.first = self.factory.createPart(self.child, {'part_num': 'First', 'value': 1, 'units': 'kR', 'description': 'hidden'})
        self.second = self.factory.createPart(self.child, {'part_num': 'Second', 'value': 2, 'units': 'kR'})
        self.repo = ProjectRepository(self.factory.scheme)
        self.project_id = self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='missing')]), 'test', 'file:///tmp/sidebar')
        self.component_id = self.repo.components(self.project_id)[0]['id']
        self.config = ElConfig()
        self.config.filename = str(self.root / 'test.conf')
        self.config.set_value('language', 'en')
        self.window = MainWindow(self.factory, self.config)
        self.addCleanup(self.window.languageManager.close)
        self.addCleanup(self.window.close)
        self.controller = self.window.projWindow

    def choose(self, part):
        """Select a stock card. @param part [Part] Card in the child section."""
        self.controller.sectionSelector.select(self.child.recId)
        for row in range(self.controller.catalogModel.rowCount()):
            index = self.controller.catalogModel.index(row, 0)
            if index.data(Qt.ItemDataRole.UserRole).id == part.id:
                self.window.parts_list.setCurrentIndex(index)
                return
        self.fail('Catalog card missing')

    def test_component_model_localizes_dnp_without_changing_raw_flags_or_resetting_rows(self):
        """Keep DNP input and presentation inside the model, with language-independent stored flags.

        @return [None] Preserve stable indices and perform no SQL when rendering cached translations.
        """
        from PyQt6.QtCore import QPersistentModelIndex
        from PyQt6.QtTest import QSignalSpy
        from ElConstants import PROJECT_DNP_COLUMN, PROJECT_FIELD_VALUE_ROLE
        from ElProjectPartsModel import ProjectPartsModel
        model = self.controller.componentsModel
        self.assertIsInstance(model, ProjectPartsModel)
        dnp = model.indexForComponent(self.component_id, PROJECT_DNP_COLUMN)
        status = model.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        persistent = QPersistentModelIndex(dnp)
        resets = QSignalSpy(model.modelReset)
        self.assertEqual(dnp.data(), 'No')
        self.assertIs(dnp.data(PROJECT_FIELD_VALUE_ROLE), False)
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(dnp.data(), 'Нет')
        self.assertEqual(status.data(), 'Не найдено')
        before = list(self.factory.scheme.db.conn.iterdump())
        with mock.patch.object(self.factory.scheme.db, 'execute', side_effect=AssertionError('SQL while translating')):
            model.retranslate()
        self.assertEqual(list(self.factory.scheme.db.conn.iterdump()), before)
        self.assertTrue(model.setData(dnp, 'Да', Qt.ItemDataRole.EditRole))
        self.assertEqual(dnp.data(), 'Да')
        self.assertIs(dnp.data(PROJECT_FIELD_VALUE_ROLE), True)
        self.assertEqual(status.data(), 'Не используется')
        self.assertTrue(self.repo.components(self.project_id)[0]['dnp'])
        before = list(self.factory.scheme.db.conn.iterdump())
        self.window.languageManager.setLanguage('en')
        self.assertEqual(dnp.data(), 'Yes')
        self.assertEqual(status.data(), 'Not Used')
        self.assertEqual(list(self.factory.scheme.db.conn.iterdump()), before)
        self.assertTrue(model.setData(dnp, 'No', Qt.ItemDataRole.EditRole))
        self.assertEqual(dnp.data(), 'No')
        self.assertFalse(self.repo.components(self.project_id)[0]['dnp'])
        self.assertTrue(persistent.isValid())
        self.assertEqual(len(resets), 0)
        self.assertFalse(model.setData(dnp, 'invalid', Qt.ItemDataRole.EditRole))
        self.assertFalse(model.componentValue(self.component_id, 'dnp'))

    def test_component_model_reports_failed_dnp_edit_without_changing_display(self):
        """Keep editor, raw cache and database consistent when the data layer rejects a DNP change.

        @return [None] Emit a diagnostic with traceback and preserve the original flag.
        """
        from ElConstants import PROJECT_DNP_COLUMN, PROJECT_FIELD_VALUE_ROLE
        model = self.controller.componentsModel
        dnp = model.indexForComponent(self.component_id, PROJECT_DNP_COLUMN)
        before = list(self.factory.scheme.db.conn.iterdump())
        with mock.patch('ElProjectPartsModel.ElDBDataProj.setComponentDnp', side_effect=ValueError('Rejected')), \
                mock.patch('ElProjWindow.QMessageBox.critical') as error, \
                self.assertLogs('ElProjectPartsModel', level='ERROR') as logs:
            self.assertFalse(model.setData(dnp, 'Yes', Qt.ItemDataRole.EditRole))
        error.assert_called_once()
        self.assertIsNotNone(logs.records[0].exc_info)
        self.assertEqual(dnp.data(), 'No')
        self.assertIs(dnp.data(PROJECT_FIELD_VALUE_ROLE), False)
        self.assertEqual(list(self.factory.scheme.db.conn.iterdump()), before)

    def test_order_snapshot_keeps_only_selected_project_source(self):
        """Capture a confirmed card and only its selected project requirement.

        @return [None] Preserve unrelated demand for the same card and ignore unconfirmed candidates.
        """
        from ElData import ElDBDataParts
        self.repo.set_match(self.component_id, self.first.id)
        other_id = self.repo.save(ImportedProject('Other', components=[
            ImportedComponent('other', 'R2', kind='resistor', value_raw='missing')]),
            'test', 'file:///tmp/order-other')
        self.repo.set_match(self.repo.components(other_id)[0]['id'], self.first.id)
        for project_id in (self.project_id, other_id):
            self.factory.scheme.setProjectReserved(project_id, True)
        part_id, snapshot = ElDBDataParts.projectOrderSnapshot(
            self.factory, self.project_id, self.component_id, self.child.recId)
        self.assertEqual(part_id, self.first.id)
        self.assertEqual(snapshot['part_num'], 'First')
        self.assertEqual([source['component_id'] for source in snapshot['_purchase_sources']],
                         [self.component_id])
        self.assertEqual(self.window.view.count(), 3)

    def test_not_used_status_and_manual_dnp_removal_enable_explicit_reservation(self):
        """Clear DNP through the clicked row without reserving it or losing another row's reservation.

        @return [None] Persist the edit, show grey Not Used before it, and release all manual reservations.
        """
        from ElConstants import PROJECT_NOT_USED_COLOR
        from ElData import ElDBDataProj
        from ElWindowTexts import (projectClearDnpText, projectComponentReservationText,
                                   projectReleaseAllReservationsText)
        self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('d1', 'D1', kind='diode', value_raw='LED', dnp=True),
            ImportedComponent('d2', 'D2', kind='diode', value_raw='1N4007')]),
            'test', 'file:///tmp/sidebar', self.project_id)
        ids = {row['reference']: row['id'] for row in self.repo.components(self.project_id)}
        for reference, part in (('D1', self.first), ('D2', self.second)):
            self.repo.set_match(ids[reference], part.id)
            part['quantity'] = 5
            part.save()
        self.controller.refreshMatching()
        self.controller.setComponentReservation(ids['D2'], True)
        self.window.view.setCurrentWidget(self.window.project_tab)
        self.window.show()
        app.processEvents()
        row = next(row for row in range(self.controller.componentsModel.rowCount())
                   if self.controller.componentsModel.index(row, 1).data() == 'D1')
        status = self.controller.componentsModel.index(row, PROJECT_MATCH_STATUS_COLUMN)
        point = self.window.prj_parts_all.visualRect(status.siblingAtColumn(1)).center()
        self.assertEqual(status.data(), 'Not Used')
        self.assertEqual(status.data(Qt.ItemDataRole.ForegroundRole).name(), PROJECT_NOT_USED_COLOR)

        def choose(text):
            """Choose a translated action. @param text [str]. @return [callable] Menu selector."""
            def execute(menu, position):
                """Pick an enabled action. @param menu [QMenu]; position [QPoint]. @return [QAction]."""
                action = next(action for action in menu.actions() if action.text() == text)
                self.assertTrue(action.isEnabled())
                return action
            return execute

        self.window.languageManager.setLanguage('ru')
        self.assertEqual(status.data(), 'Не используется')
        with mock.patch('ElProjWindow.QMenu.exec', new=choose(projectClearDnpText())):
            self.controller.matchMenu(point)
        self.assertEqual(status.data(), 'Найдено')
        self.assertFalse(next(row for row in self.repo.components(self.project_id) if row['id'] == ids['D1'])['dnp'])
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), {ids['D2']})
        with mock.patch('ElProjWindow.QMenu.exec', new=choose(projectComponentReservationText(False))):
            self.controller.matchMenu(point)
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), set(ids.values()))
        with mock.patch('ElProjWindow.QMenu.exec', new=choose(projectReleaseAllReservationsText())):
            self.controller.matchMenu(point)
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), set())
        self.assertEqual(self.factory.scheme.reservedQuantities(), {})
        self.assertEqual(status.data(), 'Найдено')
        reopened = DBFactory(self.factory.db_file)
        self.addCleanup(reopened.disconnect)
        self.assertFalse(next(row for row in ProjectRepository(reopened.scheme).components(self.project_id)
                              if row['id'] == ids['D1'])['dnp'])

    def test_context_reservation_targets_one_row_and_bulk_button_reserves_remaining_rows(self):
        """Reserve/release the clicked position independently and retain the whole-project command.

        @return [None] Preserve other row memberships and support translated context-menu actions.
        """
        from ElData import ElDBDataProj
        from ElWindowTexts import projectComponentReservationText
        self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='one'),
            ImportedComponent('b', 'R2', kind='resistor', value_raw='two')]),
            'test', 'file:///tmp/sidebar', self.project_id)
        ids = [row['id'] for row in self.repo.components(self.project_id)]
        for component_id, part in zip(ids, (self.first, self.second)):
            self.repo.set_match(component_id, part.id)
            part['quantity'] = 5
            part.save()
        self.controller.refreshMatching()
        self.window.view.setCurrentWidget(self.window.project_tab)
        self.window.show()
        app.processEvents()
        index = self.controller.componentsModel.index(0, 1)
        point = self.window.prj_parts_all.visualRect(index).center()

        def reserve(menu, position):
            """Choose row reservation. @param menu [QMenu]; position [QPoint]. @return [QAction]."""
            return next(action for action in menu.actions() if action.text() == projectComponentReservationText(False))

        def release(menu, position):
            """Choose row release. @param menu [QMenu]; position [QPoint]. @return [QAction]."""
            return next(action for action in menu.actions() if action.text() == projectComponentReservationText(True))

        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(1, 0))
        with mock.patch('ElProjWindow.QMenu.exec', new=reserve):
            self.controller.matchMenu(point)
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), {ids[0]})
        self.assertEqual(self.window.reserve_cmd.text(), 'Reserve parts')
        self.assertTrue(self.window.d_proj_link_cmd.isEnabled())
        self.window.languageManager.setLanguage('ru')
        with mock.patch('ElProjWindow.QMenu.exec', new=release):
            self.controller.matchMenu(point)
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), set())
        with mock.patch('ElProjWindow.QMenu.exec', new=reserve):
            self.controller.matchMenu(point)
        self.window.reserve_cmd.click()
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), set(ids))
        self.window.reserve_cmd.click()
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), set())

    def test_reserved_status_requires_button_confirmed_link_and_sufficient_stock(self):
        """Show Reserved only for sufficiently stocked confirmed links after explicit reservation.

        @return [None] Preserve missing/shortage statuses and restore reservations after reload and release.
        """
        from ElConstants import PROJECT_RESERVED_COLOR, PROJECT_SHORTAGE_COLOR
        from ElData import ElDBDataProj
        self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='enough'),
            ImportedComponent('b', 'R2', kind='resistor', value_raw='shortage'),
            ImportedComponent('c', 'R3', kind='resistor', value_raw='unmatched')]),
            'test', 'file:///tmp/sidebar', self.project_id)
        components = {row['reference']: row['id'] for row in self.repo.components(self.project_id)}
        self.first['quantity'] = 5
        self.first.save()
        self.second['quantity'] = 0
        self.second.save()
        self.repo.set_match(components['R1'], self.first.id)
        self.repo.set_match(components['R2'], self.second.id)
        self.controller.refreshMatching()

        def statuses():
            """Read visible status cells by project reference. @return [dict[str, QModelIndex]]."""
            return {self.controller.componentsModel.index(row, 1).data():
                    self.controller.componentsModel.index(row, PROJECT_MATCH_STATUS_COLUMN)
                    for row in range(self.controller.componentsModel.rowCount())}

        self.assertEqual(statuses()['R1'].data(), 'Found')
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), set())
        self.window.reserve_cmd.click()
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id),
                         {components['R1'], components['R2']})
        for language in ('en', 'ru'):
            self.window.languageManager.setLanguage(language)
            self.controller.loadComponents(self.controller.project)
            state = statuses()
            self.assertEqual(state['R1'].data(), 'Зарезервировано' if language == 'ru' else 'Reserved')
            self.assertEqual(state['R1'].data(Qt.ItemDataRole.ForegroundRole).name(), PROJECT_RESERVED_COLOR)
            self.assertEqual(state['R2'].data(), 'Не хватает' if language == 'ru' else 'Not enough')
            self.assertEqual(state['R2'].data(Qt.ItemDataRole.ForegroundRole).name(), PROJECT_SHORTAGE_COLOR)
            self.assertEqual(state['R3'].data(), 'Не найдено' if language == 'ru' else 'Not Found')
        reopened = DBFactory(self.factory.db_file)
        self.addCleanup(reopened.disconnect)
        self.assertEqual(ElDBDataProj.reservedComponents(reopened, self.project_id),
                         {components['R1'], components['R2']})
        self.window.reserve_cmd.click()
        self.assertEqual(statuses()['R1'].data(), 'Найдено')
        self.assertEqual(statuses()['R2'].data(), 'Не хватает')
        self.assertEqual(statuses()['R3'].data(), 'Не найдено')
        self.assertEqual(ElDBDataProj.reservedComponents(self.factory, self.project_id), set())

    def test_context_order_uses_clicked_row_and_shared_creation_path(self):
        """Order the right-clicked row even while another project row is selected.

        @return [None] Preserve shared shortage behavior and localized menu captions.
        """
        from PyQt6.QtWidgets import QDialog
        self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='missing'),
            ImportedComponent('b', 'R2', kind='resistor', value_raw='other')]),
            'test', 'file:///tmp/sidebar', self.project_id)
        rows = self.repo.components(self.project_id)
        target = next(row for row in rows if row['reference'] == 'R2')
        self.repo.set_match(target['id'], self.second.id)
        self.second['quantity'] = 0
        self.second.save()
        self.controller.refreshMatching()
        self.window.view.setCurrentWidget(self.window.project_tab)
        self.window.show()
        app.processEvents()
        target_index = next(self.controller.componentsModel.index(row, 1)
            for row in range(self.controller.componentsModel.rowCount())
            if self.controller.componentsModel.index(row, 0).data(Qt.ItemDataRole.UserRole) == target['id'])
        point = self.window.prj_parts_all.visualRect(target_index).center()

        def choose_order(menu, position):
            """Choose the translated shared order command. @param menu [QMenu]; position [QPoint]."""
            return next(action for action in menu.actions()
                        if action.text() == self.window.order_part_cmd.text())

        for language in ('en', 'ru'):
            self.window.languageManager.setLanguage(language)
            self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
            with mock.patch('ElProjWindow.QMenu.exec', new=choose_order), \
                    mock.patch('ElOrderProcessing.OrderDialog') as dialog:
                dialog.return_value.exec.return_value = QDialog.DialogCode.Rejected
                self.controller.matchMenu(point)
                self.assertEqual(dialog.call_args.kwargs['part_id'], self.second.id)
                self.assertEqual(dialog.call_args.kwargs['quantity'], 1)
                self.assertEqual(self.controller.selectedComponentId, target['id'])

    def test_confirmed_match_status_compares_current_stock_and_uses_requested_colors(self):
        """Refresh stock-sensitive captions while preserving matches and both language variants.

        @return [None] Show green Found, blue Not enough and red Not Found without writing data.
        """
        from ElConstants import PROJECT_SHORTAGE_COLOR, PROJECT_UNMATCHED_COLOR
        self.repo.set_match(self.component_id, self.first.id)
        for stock, expected, color in ((0, 'Not enough', PROJECT_SHORTAGE_COLOR),
                                       (2, 'Found', PROJECT_MATCHED_COLOR)):
            self.first['quantity'] = stock
            self.first.save()
            before = list(self.factory.scheme.db.conn.iterdump())
            self.controller.refreshMatching()
            status = self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
            self.assertEqual(status.data(), expected)
            self.assertEqual(status.data(Qt.ItemDataRole.ForegroundRole).name(), color)
            self.window.languageManager.setLanguage('ru')
            self.assertEqual(status.data(), {'Found': 'Найдено', 'Not enough': 'Не хватает'}[expected])
            self.window.languageManager.setLanguage('en')
            self.assertEqual(list(self.factory.scheme.db.conn.iterdump()), before)
        self.repo.set_match(self.component_id, None)
        self.controller.refreshMatching()
        status = self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'Not Found')
        self.assertEqual(status.data(Qt.ItemDataRole.ForegroundRole).name(), PROJECT_UNMATCHED_COLOR)

    def test_found_and_reserved_stock_must_be_unlinked_before_ordering(self):
        """Block both order entry paths and restore ordering after Reset removes the stock link."""
        from PyQt6.QtWidgets import QDialog

        self.first['quantity'] = 6
        self.first.save()
        self.repo.set_match(self.component_id, self.first.id)
        self.controller.refreshMatching()
        model = self.controller.componentsModel
        table = self.window.prj_parts_all
        table.setCurrentIndex(model.indexForComponent(self.component_id))
        status = model.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        order_button = self.window.order_part_cmd
        self.assertEqual(status.data(), 'Found')
        with mock.patch('ElOrderProcessing.OrderDialog') as dialog:
            self.assertFalse(order_button.isEnabled())
            self.window.ordersUi.startOrder()
            self.window.ordersUi.linkProjectPart(self.project_id, self.component_id)
            dialog.assert_not_called()

            self.window.reset_cmd.click()
            self.assertEqual(self.repo.matches(self.project_id), {})
            self.assertEqual(status.data(), 'Not Found')
            self.assertTrue(order_button.isEnabled())
            dialog.return_value.exec.return_value = QDialog.DialogCode.Rejected
            order_button.click()
            self.assertIsNone(dialog.call_args.kwargs['part_id'])

            model.setMatch(self.component_id, self.first.id)
            self.assertFalse(order_button.isEnabled())
            model.setReserved(self.component_id, True)
            self.assertEqual(status.data(), 'Reserved')
            dialog.reset_mock()
            self.window.ordersUi.startOrder()
            self.window.ordersUi.linkProjectPart(self.project_id, self.component_id)
            dialog.assert_not_called()

            self.window.reset_cmd.click()
            self.assertEqual(self.repo.matches(self.project_id), {})
            self.assertFalse(model.isReserved(self.component_id))
            self.assertTrue(order_button.isEnabled())

    def test_selected_matched_row_prefills_and_saves_current_shortage(self):
        """Use the selected table row and save its calculated shortage through the real dialog.

        @return [None] Ignore stale sidebar selection and persist the displayed quantity.
        """
        from PyQt6.QtCore import QTimer
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        self.repo.save(ImportedProject('Test', components=[ImportedComponent(
            str(index), 'R' + str(index), kind='resistor', value_raw='missing')
            for index in range(10)]),
            'test', 'file:///tmp/sidebar', self.project_id)
        self.repo.set_match(self.component_id, self.first.id)
        self.first['quantity'] = 6
        self.first['present'] = True
        self.first.save()
        self.controller.loadComponents(self.controller.project)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.controller.selectedComponentId = None
        MarketsDataStore(self.factory.scheme).save(None, 'Shop', '', '')
        observed = []

        def accept_order():
            """Record the displayed quantity and accept the modal order. @return [None]."""
            dialog = app.activeModalWidget()
            observed.append(dialog.ui.quantity.value())
            dialog.ui.order_id.setText('CALCULATED')
            dialog.accept()

        QTimer.singleShot(0, accept_order)
        self.window.order_part_cmd.click()
        order = OrdersDataStore(self.factory.scheme).orders()[0]
        self.assertEqual(observed, [4])
        self.assertEqual((order['part_id'], order['quantity']), (self.first.id, 4))

    def test_order_shortage_accounts_for_other_reserves_and_excludes_own(self):
        """Calculate fresh shortages before and after reservation without counting own demand twice.

        @return [None] Retain other positions' reserves and apply stock changes immediately.
        """
        from ElData import ElDBDataParts
        self.repo.save(ImportedProject('Test', components=[ImportedComponent(
            str(index), 'R' + str(index), kind='resistor', value_raw='missing')
            for index in range(10)]),
            'test', 'file:///tmp/sidebar', self.project_id)
        self.repo.set_match(self.component_id, self.first.id)
        self.first['quantity'] = 6
        self.first['present'] = True
        self.first.save()
        other_id = self.repo.save(ImportedProject('Other', components=[ImportedComponent(
            str(index), 'R' + str(index), kind='resistor', value_raw='other')
            for index in range(3)]), 'test', 'file:///tmp/other-order')
        self.repo.set_match(self.repo.components(other_id)[0]['id'], self.first.id)
        self.factory.scheme.setProjectReserved(other_id, True)
        for reserved in (False, True):
            with self.subTest(reserved=reserved):
                self.factory.scheme.setProjectReserved(self.project_id, reserved)
                self.assertEqual(ElDBDataParts.projectOrderQuantity(
                    self.factory, self.project_id, self.component_id), 7)
        for stock, present, expected in ((20, True, 0), (0, True, 10),
                                         ('', True, 0), ('', False, 10),
                                         (None, True, 0), (None, False, 10)):
            with self.subTest(stock=stock, present=present):
                with self.factory.scheme.db.conn:
                    self.factory.scheme.db.conn.execute(
                        'UPDATE PARTS SET quantity=?,present=? WHERE id=?',
                        (stock, present, self.first.id))
                self.assertEqual(ElDBDataParts.projectOrderQuantity(
                    self.factory, self.project_id, self.component_id), expected)

    def test_unmatched_order_stays_manual_and_empty_selection_opens_nothing(self):
        """Skip stock arithmetic for unmatched rows and require a selected prj_parts_all row.

        @return [None] Open with the full project demand and never reuse a stale sidebar selection.
        """
        from PyQt6.QtWidgets import QDialog
        scheme = self.factory.scheme
        with scheme.db.conn:
            scheme.db.conn.execute('UPDATE PROJECT_COMPONENTS SET quantity=4 WHERE id=?', (self.component_id,))
        self.controller.loadComponents(self.controller.project)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        with mock.patch('ElOrderProcessing.OrderDialog') as dialog:
            dialog.return_value.exec.return_value = QDialog.DialogCode.Rejected
            self.window.order_part_cmd.click()
            self.assertIsNone(dialog.call_args.kwargs['part_id'])
            self.assertEqual(dialog.call_args.kwargs['quantity'], 4)
            self.window.prj_parts_all.clearSelection()
            self.window.order_part_cmd.click()
            self.assertEqual(dialog.call_count, 1)

    def test_unreserved_project_position_supplies_order_snapshot(self):
        """Capture imported properties without requiring reservation or a catalog card.

        @return [None] Retain source identity and skip missing or ignored project positions.
        """
        from ElData import ElDBDataParts
        part_id, snapshot = ElDBDataParts.projectOrderSnapshot(
            self.factory, self.project_id, self.component_id, self.child.recId)
        self.assertIsNone(part_id)
        self.assertEqual(snapshot['part_num'], 'missing')
        self.assertEqual(snapshot['type_id'], self.child.recId)
        self.assertEqual(snapshot['_purchase_sources'][0]['project_id'], self.project_id)
        self.assertEqual(ElDBDataParts.projectOrderSnapshot(
            self.factory, self.project_id, None, self.child.recId), (None, {}))
        self.factory.scheme.setProjectComponentIgnored(self.component_id, True)
        self.assertEqual(ElDBDataParts.projectOrderSnapshot(
            self.factory, self.project_id, self.component_id, self.child.recId), (None, {}))

    def test_order_project_button_uses_selected_projects_plugin_without_switching_tabs(self):
        """Open the ordered project using its own plugin and preserve project-tab selection.

        @return [None] Verify detached arguments and safe handling after the project is deleted.
        """
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        from ElData.ElDBDataPlagins import PluginDataStore
        plugin = dict(id='order-plugin', plugin_type='project_import', name='Order plugin', version='1',
                      api_version=1, system_id='test', system_name='Test', description='',
                      author='', enabled=1, manifest_json='{}')
        with self.factory.scheme.db.conn:
            self.factory.scheme.storePluginMetadata(plugin)
        PluginDataStore(self.factory.scheme).saveApplications(
            {'order-plugin': ('/tmp/Project application', '--project "{file}"')})
        project_id = self.repo.save(ImportedProject('Ordered project', components=[]),
                                    'order-plugin', 'file:///tmp/ordered%20board.kicad_pro')
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Shop', '', '')
        order_id = OrdersDataStore(self.factory.scheme).create(market_id, 'PROJECT', part_data={
            '_purchase_sources': [dict(project_id=project_id, project_name='Ordered project',
                                       model='Part', quantity=2, reference='R1, R2')]})
        orders = self.window.ordersUi
        original = self.controller.project
        orders.refreshOrders(order_id)
        self.assertTrue(self.window.ord_proj_open_cmd.isEnabled())
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(orders.projectPartsModel.headerData(0, Qt.Orientation.Horizontal), 'Поле')
        self.assertEqual(self.window.ord_proj_open_cmd.text(), 'Открыть проект')
        self.assertEqual(orders.projectPartsModel.index(3, 1).data(), 2)
        with mock.patch('ElProjWindow.QProcess.startDetached', return_value=(True, 123)) as launch:
            self.window.ord_proj_open_cmd.click()
        launch.assert_called_once_with('/tmp/Project application', ['--project', '/tmp/ordered board.kicad_pro'])
        self.assertIs(self.controller.project, original)
        self.factory.scheme.deleteImportedProject(project_id)
        with mock.patch('ElProjWindow.QProcess.startDetached') as launch:
            self.window.ord_proj_open_cmd.click()
        launch.assert_not_called()
        self.assertFalse(self.window.ord_proj_open_cmd.isEnabled())

    def test_delivery_signals_rematch_and_select_received_catalog_card(self):
        """Receive an unmatched part and update project matching and both catalog selectors.

        @return [None] Verify committed signals, preserved component/confirmed link and exact catalog selection.
        """
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtTest import QSignalSpy
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        self.repo.set_match(self.component_id, self.first.id)
        self.controller.refreshMatching()
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Delivery shop', '', '')
        store = OrdersDataStore(self.factory.scheme)
        order_id = store.create(market_id, 'RECEIVED-SIGNALS', quantity=4, part_data={
            'type_id': self.child.recId, 'part_num': 'missing', 'value': 3, 'units': 'kR', 'package': '0603'})
        orders = self.window.ordersUi
        matching_signal = QSignalSpy(orders.partReceived)
        catalog_signal = QSignalSpy(orders.catalogSelectionRequested)
        committed = []
        orders.partReceived.connect(lambda part_id: committed.append(
            (store.orders()[0]['status'], self.factory.loadElementById(part_id)['quantity'])))
        self.window.searchStr.setText('First')
        self.window.onSearch()
        self.assertTrue(self.window.partsTable.searchMode)
        self.window.view.setCurrentWidget(self.window.orders_tab)
        orders.refreshOrders(order_id)

        def deliver():
            """Accept the real delivery prompt. @return [None] Choose Delivered by button role."""
            prompt = QApplication.activeModalWidget()
            next(button for button in prompt.buttons()
                 if prompt.buttonRole(button) == QMessageBox.ButtonRole.AcceptRole).click()

        QTimer.singleShot(0, deliver)
        with mock.patch.object(orders.ordersStore, 'complete', side_effect=ValueError('Delivery failed')), \
                mock.patch('ElOrderProcessing.QMessageBox.critical') as error, \
                self.assertLogs('ElOrderProcessing', level='ERROR'):
            self.window.order_complete_cmd.click()
        error.assert_called_once()
        self.assertEqual(len(matching_signal), 0)
        self.assertEqual(len(catalog_signal), 0)
        self.assertTrue(self.window.partsTable.searchMode)
        QTimer.singleShot(0, deliver)
        with mock.patch('ElOrderProcessing.QMessageBox.critical') as error:
            self.window.order_complete_cmd.click()
        error.assert_not_called()
        part_id = store.orders()[0]['part_id']
        self.assertEqual(list(matching_signal), [[part_id]])
        self.assertEqual(list(catalog_signal), [[part_id]])
        self.assertEqual(committed, [('completed', 4)])
        self.assertEqual(self.controller.selectedComponentId, self.component_id)
        self.assertEqual(self.window.prj_parts_all.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole),
                         self.component_id)
        self.assertIn(part_id, [candidate.part_id for candidate in self.controller.matchingCandidates[self.component_id]])
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        self.assertEqual(self.controller.sectionSelector.currentTypeId, self.child.recId)
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, part_id)
        self.assertEqual(self.window.types_tree_view.currentIndex().data(Qt.ItemDataRole.UserRole).recId,
                         self.child.recId)
        self.assertFalse(self.window.partsTable.searchMode)
        self.assertEqual(self.window.searchStr.text(), '')
        self.assertEqual(self.window.partsTable.getSelected().id, part_id)
        self.assertIs(self.window.view.currentWidget(), self.window.orders_tab)
        repeat_id = store.create(market_id, 'RECEIVED-AGAIN', part_id=part_id, quantity=2)
        store.updatePartField(repeat_id, 'part_num', 'Changed received model')
        orders.refreshOrders(repeat_id)
        QTimer.singleShot(0, deliver)
        with mock.patch('ElOrderProcessing.QMessageBox.critical') as error:
            self.window.order_complete_cmd.click()
        error.assert_not_called()
        self.assertEqual(list(matching_signal), [[part_id], [part_id]])
        self.assertEqual(list(catalog_signal), [[part_id], [part_id]])
        self.assertIn(part_id, [candidate.part_id for candidate in self.controller.matchingCandidates[self.component_id]])
        self.assertEqual(self.window.partsTable.getSelected().id, part_id)
        self.assertEqual(self.window.partsTable.getSelected()['quantity'], 6)
        self.assertEqual(self.window.partsTable.getSelected()['part_num'], 'missing')

    def test_order_creation_removes_purchase_until_cancelled(self):
        """Move a purchase position into a persisted order, restoring it only on order cancellation.

        @return [None] Verify real creation/cancellation dialogs, refresh persistence and dismissed creation.
        """
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        MarketsDataStore(self.factory.scheme).save(None, 'Order shop', '', '')
        self.window.reserve_cmd.click()
        self.assertEqual(len(self.factory.scheme.loadPurchaseRows()), 1)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
        self.window.order_part_cmd.click()
        self.assertEqual(len(self.factory.scheme.loadPurchaseRows()), 1)
        self.assertEqual(OrdersDataStore(self.factory.scheme).orders(), [])

        def create_order():
            """Create the selected purchase order. @return [None] Accept the real form."""
            dialog = QApplication.activeModalWidget()
            dialog.ui.order_id.setText('PURCHASE-MOVED')
            dialog.ui.description.setText('From the project')
            dialog.accept()

        QTimer.singleShot(0, create_order)
        self.window.order_part_cmd.click()
        self.assertEqual(len(self.factory.scheme.loadPurchaseRows()), 0)
        self.assertEqual(OrdersDataStore(self.factory.scheme).orders()[0]['description'], 'From the project')
        status = self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'Ordered')
        self.assertTrue(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual(status.data(Qt.ItemDataRole.ForegroundRole).name(), PROJECT_ORDERED_COLOR.lower())
        self.assertEqual(self.propertyIndex('part_num').data(), 'missing')
        self.controller.loadComponents(self.controller.project)
        self.assertEqual(self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN).data(), 'Ordered')
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN).data(), 'Заказано')
        self.window.languageManager.setLanguage('en')
        self.assertEqual(len(self.factory.scheme.loadPurchaseRows()), 0)
        other = DBFactory(self.factory.db_file)
        self.addCleanup(other.disconnect)
        self.assertEqual(other.scheme.loadPurchaseRows(), [])
        self.assertEqual(other.scheme.orderedProjectComponents(self.project_id), {self.component_id})

        def cancel_order():
            """Revoke the active order. @return [None] Select its real cancellation button."""
            prompt = QApplication.activeModalWidget()
            next(button for button in prompt.buttons()
                 if prompt.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole).click()

        QTimer.singleShot(0, cancel_order)
        self.window.order_complete_cmd.click()
        self.assertEqual(len(self.factory.scheme.loadPurchaseRows()), 1)
        self.assertEqual(self.factory.scheme.loadPurchaseRows()[0]['quantity'], 1)
        self.assertEqual(OrdersDataStore(self.factory.scheme).orders()[0]['status'], 'Cancel')
        status = self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'Not Found')
        self.assertFalse(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual(other.scheme.orderedProjectComponents(self.project_id), set())

    def test_link_existing_orders_updates_status_only_with_sufficient_quantity(self):
        """Allocate order quantities across existing links and refresh the selected project's status."""
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        from ElWindowTexts import projectOrderedStatusText
        from ElConstants import PROJECT_MATCH_STATUS_COLUMN, PROJECT_ORDERED_ROLE, PROJECT_TABLE_FIELDS

        scheme = self.factory.scheme
        description = 'Imported project resistor'
        footprint = 'Resistor_SMD:R_0805_2012Metric'
        scheme.db.execute('UPDATE PROJECT_COMPONENTS SET quantity=5,description=?,footprint=? WHERE id=?',
                          (description, footprint, self.component_id))
        scheme.db.commit()
        self.controller.loadComponents(self.controller.project)
        column = PROJECT_TABLE_FIELDS.index('description')
        self.assertEqual(self.controller.componentsModel.indexForComponent(self.component_id, column).data(),
                         description)
        footprint_index = self.controller.componentsModel.indexForComponent(
            self.component_id, PROJECT_TABLE_FIELDS.index('footprint'))
        self.assertIn(footprint, footprint_index.data(Qt.ItemDataRole.ToolTipRole))
        scheme.setProjectReserved(self.project_id, True)
        shop = MarketsDataStore(scheme).save(None, 'Source shop', '', '')
        store = OrdersDataStore(scheme)
        first = store.create(shop, 'PARTIAL', quantity=2,
                             part_data={'type_id': self.child.recId, 'part_num': 'First shipment'})
        second = store.create(shop, 'REMAINDER', quantity=3,
                              part_data={'type_id': self.child.recId, 'part_num': 'Second shipment'})
        closed = store.create(shop, 'CANCELLED')
        store.complete(closed, False)

        def link(order_id):
            """Choose the order in the real modal form and commit the project link.

            @param order_id [int] Active order selected for this position.
            @return [None] Return after the chooser closes.
            """
            def choose():
                """Select the specified order. @return [None] Accept the chooser."""
                dialog = QApplication.activeModalWidget()
                ui = dialog.ui
                self.assertFalse(ui.order_mode_frm.isHidden())
                self.assertTrue(ui.new_order_radio.isChecked())
                self.assertFalse(ui.new_order_frm.isHidden())
                self.assertTrue(ui.exist_order_frm.isHidden())
                ui.exist_order_radio.click()
                self.assertTrue(ui.new_order_frm.isHidden())
                self.assertFalse(ui.exist_order_frm.isHidden())
                ok = ui.buttonBox.button(ui.buttonBox.StandardButton.Ok)
                self.assertFalse(ok.isEnabled())
                table = ui.exist_order_tbl
                model = table.model()
                self.assertEqual((model.rowCount(), model.columnCount()), (3, 2))
                rows = {model.index(row, 0).data(Qt.ItemDataRole.UserRole): row
                        for row in range(model.rowCount())}
                self.assertFalse(model.index(rows[closed], 0).flags() & Qt.ItemFlag.ItemIsEnabled)
                table.selectRow(rows[order_id])
                self.assertTrue(ok.isEnabled())
                dialog.accept()

            QTimer.singleShot(0, choose)
            self.window.prj_parts_all.setCurrentIndex(
                self.controller.componentsModel.indexForComponent(self.component_id, 0))
            self.window.order_part_cmd.click()

        link(first)
        order_parts = self.window.ordersUi.projectPartsModel
        self.assertEqual(order_parts.index(5, 1).data(), description)
        status = self.controller.componentsModel.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.assertFalse(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual([row['quantity'] for row in scheme.loadPurchaseRows()], [3])
        link(first)
        self.assertEqual(len(store.projectSources(next(row for row in store.orders() if row['id'] == first))), 1)
        link(second)
        self.assertTrue(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual(status.data(), projectOrderedStatusText())
        self.assertEqual(self.propertyIndex('part_num').data(), 'First shipment')
        self.assertEqual(scheme.loadPurchaseRows(), [])
        store.complete(first, False)
        self.controller.refreshOrderStatuses()
        self.assertFalse(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual([row['quantity'] for row in scheme.loadPurchaseRows()], [2])

    def test_direct_order_requires_minimum_and_displays_saved_part_properties(self):
        """Reject a quantity below the shortage and display the accepted order snapshot."""
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore

        scheme = self.factory.scheme
        with scheme.db.conn:
            scheme.db.conn.execute('UPDATE PROJECT_COMPONENTS SET quantity=4 WHERE id=?', (self.component_id,))
            scheme.db.conn.execute('UPDATE PARTS SET quantity=1 WHERE id=?', (self.first.id,))
        self.repo.set_match(self.component_id, self.first.id)
        self.controller.refreshMatching()
        MarketsDataStore(scheme).save(None, 'Order shop', '', '')
        model = self.controller.componentsModel
        status = model.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.window.prj_parts_all.setCurrentIndex(status)

        quantities = []
        store = OrdersDataStore(scheme)

        def place_order():
            """Record the proposed minimum and retry after an undersized order is rejected."""
            dialog = QApplication.activeModalWidget()
            quantities.append(dialog.ui.quantity.value())
            dialog.ui.order_id.setText('DIRECT-MINIMUM')
            dialog.ui.quantity.setValue(1)
            dialog.accept()
            quantities.append(len(store.orders()))
            dialog.ui.quantity.setValue(3)
            dialog.accept()

        QTimer.singleShot(0, place_order)
        with mock.patch('ElOrderDialog.QMessageBox.warning') as warning:
            self.window.order_part_cmd.click()
        self.assertEqual(quantities, [3, 0])
        warning.assert_called_once()
        self.assertIn('3', warning.call_args.args[2])
        self.assertEqual(status.data(), 'Ordered')
        self.assertEqual(self.propertyIndex('part_num').data(), 'First')
        self.assertEqual(store.orders()[0]['quantity'], 3)
        order_id = store.orders()[0]['id']
        orders = self.window.ordersUi
        order_model = orders.orderedPartModel
        part_num = next(order_model.index(row, 1) for row in range(order_model.rowCount())
                        if order_model.index(row, 0).data(Qt.ItemDataRole.UserRole)[1] == 'part_num')
        self.assertTrue(order_model.setData(part_num, 'Supplier model'))
        self.assertEqual(self.propertyIndex('part_num').data(), 'Supplier model')
        self.choose(self.second)
        self.assertEqual(self.propertyIndex('part_num').data(), 'Supplier model')
        store.complete(order_id, False)
        self.controller.refreshOrderStatuses()
        self.assertFalse(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual(self.propertyIndex('part_num').data(), 'Second')

    def test_reset_unlinks_ordered_position_without_removing_other_sources(self):
        """Reset a selected position and keep the active order and its other project links."""
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore

        scheme = self.factory.scheme
        self.repo.set_match(self.component_id, self.first.id)
        other_id = self.repo.save(ImportedProject('Other', components=[
            ImportedComponent('other', 'R2', kind='resistor', value_raw='missing')]),
            'test', 'file:///tmp/reset-order-other')
        other_component = self.repo.components(other_id)[0]['id']
        shop = MarketsDataStore(scheme).save(None, 'Reset shop', '', '')
        store = OrdersDataStore(scheme)
        order_id = store.create(shop, 'RESET-ORDER', part_id=self.first.id, quantity=2)
        store.linkProjectPart(order_id, self.project_id, self.component_id)
        store.linkProjectPart(order_id, other_id, other_component)
        self.controller.refreshMatching()
        model = self.controller.componentsModel
        status = model.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.window.prj_parts_all.setCurrentIndex(status)
        self.assertEqual(status.data(), 'Ordered')

        self.window.reset_cmd.click()

        self.assertEqual(status.data(), 'Not Found')
        self.assertFalse(status.data(PROJECT_ORDERED_ROLE))
        self.assertNotIn(self.component_id, self.repo.matches(self.project_id))
        order, = store.orders()
        self.assertEqual(order['status'], 'in_progress')
        self.assertEqual(order['quantity'], 2)
        self.assertEqual([source['component_id'] for source in store.projectSources(order)], [other_component])
        store.complete(order_id, True)
        self.controller.refreshOrderStatuses()
        self.assertEqual(status.data(), 'Not Found')
        self.assertEqual(self.repo.matches(other_id)[other_component]['part_id'], self.first.id)

    def test_reset_only_order_source_keeps_order_in_current_list(self):
        """Reset the only linked position and retain the active order and its original quantity."""
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore

        scheme = self.factory.scheme
        shop = MarketsDataStore(scheme).save(None, 'Reset shop', '', '')
        store = OrdersDataStore(scheme)
        order_id = store.create(shop, 'RESET-ONLY-SOURCE', part_id=self.first.id, quantity=7)
        store.linkProjectPart(order_id, self.project_id, self.component_id)
        self.window.ordersUi.refreshOrders(order_id)
        self.controller.refreshOrderStatuses()
        model = self.controller.componentsModel
        status = model.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.window.prj_parts_all.setCurrentIndex(status)
        self.assertEqual(status.data(), 'Ordered')
        self.assertEqual(len(store.projectSources(store.orders()[0])), 1)

        self.window.reset_cmd.click()

        self.assertEqual(status.data(), 'Not Found')
        order, = store.orders()
        self.assertEqual(order['id'], order_id)
        self.assertEqual(order['quantity'], 7)
        self.assertEqual(store.projectSources(order), [])
        current_orders = self.window.cur_order_tbl.model()
        self.assertEqual(current_orders.rowCount(), 1)
        displayed_order = current_orders.index(0, 0).data(Qt.ItemDataRole.UserRole)
        self.assertEqual(displayed_order['id'], order_id)
        self.assertEqual(displayed_order['quantity'], 7)
        self.assertEqual(self.window.hist_order_tbl.model().rowCount(), 0)

    def test_orders_cover_only_original_purchase_requirements(self):
        """Keep changed requirements and new projects visible while retaining delivered positions as covered.

        @return [None] Do not suppress unrelated demand for the same card or changed imported values.
        """
        from ElData import ElDBDataParts
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        self.factory.scheme.setProjectReserved(self.project_id, True)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        part_id, snapshot = ElDBDataParts.projectOrderSnapshot(self.factory, self.project_id,
            self.component_id, self.child.recId)
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Source shop', '', '')
        store = OrdersDataStore(self.factory.scheme)
        order_id = store.create(market_id, 'COVERED', part_id=part_id, part_data=snapshot)
        self.assertEqual(self.factory.scheme.loadPurchaseRows(), [])
        self.assertEqual(self.factory.scheme.orderedProjectComponents(self.project_id), {self.component_id})
        other_id = self.repo.save(ImportedProject('Other', components=[
            ImportedComponent('other', 'R2', kind='resistor', value_raw='missing')]), 'test', 'file:///tmp/other-source')
        self.factory.scheme.setProjectReserved(other_id, True)
        self.assertEqual([row['project_id'] for row in self.factory.scheme.loadPurchaseRows()], [other_id])
        store.updatePartField(order_id, 'value', 3)
        store.updatePartField(order_id, 'units', 'kR')
        model = self.controller.componentsModel
        self.controller.refreshOrderStatuses()
        status = model.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.window.languageManager.setLanguage('en')
        self.assertEqual(status.data(), 'Ordered')
        received_id = store.complete(order_id, True)
        self.controller.refreshOrderStatuses()
        self.assertFalse(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual(status.data(), 'Reserved')
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(status.data(), 'Зарезервировано')
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], received_id)
        self.assertEqual(self.factory.scheme.orderedProjectComponents(self.project_id), {self.component_id})
        self.assertEqual([row['project_id'] for row in self.factory.scheme.loadPurchaseRows()], [other_id])
        self.repo.set_match(self.component_id, received_id)
        self.factory.scheme.setProjectComponentReserved(self.component_id, True)
        self.controller.refreshOrderStatuses()
        self.assertEqual(status.data(), 'Зарезервировано')
        self.window.languageManager.setLanguage('en')
        self.assertEqual(status.data(), 'Reserved')
        self.repo.set_match(self.component_id, None)
        self.factory.scheme.setProjectReserved(self.project_id, True)
        self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='changed')]), 'test', 'file:///tmp/sidebar',
            self.project_id)
        rows = self.factory.scheme.loadPurchaseRows()
        self.assertEqual(self.factory.scheme.orderedProjectComponents(self.project_id), set())
        self.assertEqual({row['project_id'] for row in rows}, {self.project_id, other_id})
        self.assertEqual(next(row['value_raw'] for row in rows if row['project_id'] == self.project_id), 'changed')

    def test_receipt_reuses_catalog_card_and_reserves_linked_demand(self):
        """Credit existing stock and distinguish a short reservation from a fulfilled one."""
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore

        scheme = self.factory.scheme
        with scheme.db.conn:
            scheme.db.conn.execute('UPDATE PROJECT_COMPONENTS SET quantity=4 WHERE id=?', (self.component_id,))
            scheme.db.conn.execute('UPDATE PARTS SET quantity=0 WHERE id=?', (self.first.id,))
        self.controller.loadComponents(self.controller.project)
        self.window.reserve_cmd.click()
        shop = MarketsDataStore(scheme).save(None, 'Receipt shop', '', '')
        store = OrdersDataStore(scheme)
        snapshot = dict(type_id=self.child.recId, part_num='first', value=1, units='kR', description='Order notes')
        order = store.create(shop, 'PARTIAL-RECEIPT', part_data=snapshot, quantity=2)
        store.linkProjectPart(order, self.project_id, self.component_id)
        self.assertEqual(store.complete(order, True), self.first.id)
        self.controller.refreshOrderStatuses()
        status = self.controller.componentsModel.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'Not enough')
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        self.assertEqual(scheme.reservedQuantities(), {self.first.id: 4})
        self.assertEqual([row['quantity'] for row in scheme.loadPurchaseRows()], [2])
        self.assertEqual(self.factory.loadElementById(self.first.id)['description'], 'hidden')

        order = store.create(shop, 'REMAINDER', part_id=self.first.id, quantity=2)
        store.linkProjectPart(order, self.project_id, self.component_id)
        self.assertEqual(store.complete(order, True), self.first.id)
        self.controller.refreshOrderStatuses()
        self.assertEqual(status.data(), 'Reserved')
        self.assertEqual(self.factory.loadElementById(self.first.id)['quantity'], 4)
        self.assertEqual(scheme.reservedQuantities(), {self.first.id: 4})
        self.assertEqual(scheme.loadPurchaseRows(), [])

    def test_closing_project_releases_reservations_and_receipt_keeps_it_closed(self):
        """Close through the project button and retain only order and confirmed-link status."""
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore

        scheme = self.factory.scheme
        with scheme.db.conn:
            scheme.db.conn.execute('UPDATE PARTS SET quantity=0 WHERE id=?', (self.first.id,))
        self.repo.set_match(self.component_id, self.first.id)
        self.controller.refreshMatching()
        self.window.reserve_cmd.click()
        shop = MarketsDataStore(scheme).save(None, 'Closure shop', '', '')
        store = OrdersDataStore(scheme)
        order = store.create(shop, 'CLOSED-PROJECT', part_id=self.first.id)
        store.linkProjectPart(order, self.project_id, self.component_id)
        self.window.project_closure_cmd.click()
        self.assertEqual(self.window.d_reserv_status.text(), 'Closed')
        self.assertFalse(self.window.reserve_cmd.isEnabled())
        self.assertEqual(scheme.reservedQuantities(), {})
        self.assertEqual(scheme.projectOrderQuantities(self.project_id), {})
        self.assertEqual(scheme.loadPurchaseRows(), [])
        self.assertFalse(self.controller.componentsModel.canReserve(self.component_id))
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaisesRegex(ValueError, 'Closed'):
            scheme.setProjectComponentReserved(self.component_id, True)
        status = self.controller.componentsModel.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'Ordered')
        store.complete(order, True)
        self.controller.refreshOrderStatuses()
        self.assertEqual(status.data(), 'Found')
        self.assertEqual(scheme.reservedQuantities(), {})
        reopened = DBFactory(self.factory.db_file)
        self.addCleanup(reopened.disconnect)
        self.assertTrue(reopened.scheme.projectClosed(self.project_id))
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(self.window.d_reserv_status.text(), 'Закрыт')
        self.window.project_closure_cmd.click()
        self.assertEqual(self.window.d_reserv_status.text(), 'Не зарезервировано')
        self.assertTrue(self.window.reserve_cmd.isEnabled())

    def test_closing_project_makes_shared_stock_available_to_other_project(self):
        """Release one project's demand and recalculate another project's purchase shortage."""
        scheme = self.factory.scheme
        with scheme.db.conn:
            scheme.db.conn.execute('UPDATE PARTS SET quantity=1 WHERE id=?', (self.first.id,))
        self.repo.set_match(self.component_id, self.first.id)
        other_id = self.repo.save(ImportedProject('Other', components=[
            ImportedComponent('other', 'R2', kind='resistor', value_raw='missing')]),
            'test', 'file:///tmp/shared-stock')
        other_component = self.repo.components(other_id)[0]['id']
        self.repo.set_match(other_component, self.first.id)
        scheme.setProjectReserved(self.project_id, True)
        scheme.setProjectReserved(other_id, True)
        self.assertEqual(scheme.reservedQuantities(), {self.first.id: 2})
        self.assertEqual(scheme.projectOrderQuantity(other_id, other_component), 1)
        self.assertEqual([row['project_id'] for row in scheme.loadPurchaseRows()], [other_id])

        scheme.setProjectClosed(self.project_id, True)

        self.assertEqual(scheme.reservedQuantities(), {self.first.id: 1})
        self.assertEqual(scheme.projectOrderQuantity(other_id, other_component), 0)
        self.assertEqual(scheme.loadPurchaseRows(), [])

    def test_receipt_links_unreserved_position_without_reserving_stock(self):
        """Create a catalog card from the order and confirm its unreserved project link."""
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore

        scheme = self.factory.scheme
        shop = MarketsDataStore(scheme).save(None, 'New part shop', '', '')
        store = OrdersDataStore(scheme)
        order = store.create(shop, 'NEW-PART', part_data={
            'type_id': self.child.recId, 'part_num': 'New', 'value': 3, 'units': 'kR',
            'description': 'Ordered part description'})
        store.linkProjectPart(order, self.project_id, self.component_id)
        part_id = store.complete(order, True)
        self.controller.refreshOrderStatuses()
        status = self.controller.componentsModel.indexForComponent(self.component_id, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'Found')
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], part_id)
        self.assertEqual(self.factory.loadElementById(part_id)['description'], 'Ordered part description')
        self.assertEqual(scheme.reservedQuantities(), {})

    def test_manual_link_refreshes_reserved_catalog_and_shortages(self):
        """Link a reserved row and refresh purchases immediately without a release. @return [None]."""
        self.first['quantity'] = 5
        self.first.save()
        self.window.reserve_cmd.click()
        self.assertEqual(len(self.factory.scheme.loadPurchaseRows()), 1)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 2))
        self.choose(self.first)
        self.assertTrue(self.window.p_link_cmd.isEnabled())
        self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        self.assertTrue(self.factory.scheme.projectReserved(self.project_id))
        self.assertEqual(self.factory.scheme.reservedQuantities(), {})
        self.assertEqual(self.window.reserve_cmd.text(), 'Reserve parts')
        self.window.reserve_cmd.click()
        self.assertEqual(self.factory.scheme.reservedQuantities(), {self.first.id: 1})
        self.assertEqual(len(self.factory.scheme.loadPurchaseRows()), 0)
        self.assertEqual(self.controller.selectedComponentId, self.component_id)
        self.controller.refresh()
        self.assertTrue(self.window.p_link_cmd.isEnabled())


    def test_keys_properties_link_and_row_synchronization(self):
        """Join keys, hide private fields and persist a link from the component table."""
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 2))
        self.assertEqual(self.window.section_list.currentData(), self.section.recId)
        self.choose(self.first)
        self.assertEqual(self.window.parts_list.currentIndex().data(), 'First 1.0')
        values = [self.controller.propertyModel.index(row, 1).data()
                  for row in range(self.controller.propertyModel.rowCount())]
        self.assertFalse(any('hidden' in value for value in values))
        self.assertIn('First', values)
        self.assertEqual(self.controller.propertyModel.columnCount(), 2)
        names = [self.controller.propertyModel.index(row, 0).data()
                 for row in range(self.controller.propertyModel.rowCount())]
        self.assertTrue(all(name and not name.endswith(':') for name in names))
        self.window.languageManager.setLanguage('ru')
        app.processEvents()
        self.assertEqual([self.controller.propertyModel.index(row, 1).data()
                          for row in range(self.controller.propertyModel.rowCount())], values)
        self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        self.choose(self.second)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 2))
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.first.id)

    def test_project_component_table_keeps_all_rows_after_form_regeneration(self):
        """Keep unmatched positions in the Used Parts table with the filter frame hidden.

        @return [None] Verify the filter visibility, component table binding and unmatched status.
        """
        self.assertTrue(self.window.filter_frm.isHidden())
        self.assertIs(self.window.prj_parts_all.model(), self.controller.componentsModel)
        self.assertEqual(self.controller.componentsModel.rowCount(), 1)
        self.assertEqual(self.controller.componentsModel.index(0, 0).data(), 'Not Found')

    def propertyIndex(self, field):
        """Find a property's value cell. @param field [str] Catalog field name. @return [QModelIndex]."""
        for row in range(self.controller.propertyModel.rowCount()):
            if self.controller.propertyModel.item(row, 0).data(Qt.ItemDataRole.UserRole)[1] == field:
                return self.controller.propertyModel.index(row, 1)
        self.fail('Property missing: ' + field)

    def test_property_icon_uses_catalog_default_without_expanding_text_rows(self):
        """Use the same fallback as the parts table while leaving other values as compact text."""
        self.choose(self.first)
        index = self.propertyIndex('icon')
        delegate = self.window.prop_list.itemDelegateForColumn(1)
        option = QStyleOptionViewItem()
        self.assertEqual(delegate.imagePath(index), '')
        self.assertEqual(index.data(Qt.ItemDataRole.UserRole).id, self.first.id)
        fallback = delegate.defaultIconPath(index)
        self.assertTrue(fallback)
        self.assertEqual(fallback, self.window.partsTable.iconDelegate.defaultIconPath(index))
        self.assertIsNotNone(delegate.pixmap(fallback, delegate.iconSize))
        self.assertGreater(delegate.sizeHint(option, index).height(),
                           delegate.sizeHint(option, self.propertyIndex('part_num')).height())
        self.assertIsNone(self.propertyIndex('part_num').data(Qt.ItemDataRole.UserRole))

    def test_property_icon_renders_relative_file_as_an_image(self):
        """Render a real icon from the catalog icon directory instead of its filename."""
        icons = Path(self.factory.getIconsDir())
        icons.mkdir(parents=True, exist_ok=True)
        source = QImage(20, 20, QImage.Format.Format_ARGB32)
        source.fill(QColor('red'))
        self.assertTrue(source.save(str(icons / 'property-test.png')))
        card = self.factory.createPart(self.child, {'part_num': 'Picture', 'icon': 'property-test.png'})
        self.choose(card)
        index = self.propertyIndex('icon')
        delegate = self.window.prop_list.itemDelegateForColumn(1)
        self.assertEqual(delegate.imagePath(index), str(icons / 'property-test.png'))
        option = QStyleOptionViewItem()
        option.initFrom(self.window.prop_list)
        option.widget = self.window.prop_list
        option.rect = QRect(0, 0, 80, 80)
        rendered = QImage(80, 80, QImage.Format.Format_ARGB32)
        rendered.fill(QColor('white'))
        painter = QPainter(rendered)
        try:
            delegate.paint(painter, option, index)
        finally:
            painter.end()
        self.assertTrue(any(rendered.pixelColor(x, y) == QColor('red')
                            for x in range(80) for y in range(80)))

    def test_candidate_menu_previews_cards_and_hides_when_selection_is_cleared(self):
        """Show candidates for a selected component and preview choices without saving links."""
        from ElData.ElDBDataParts import CatalogMatch
        combo = self.window.candidats_list
        label = self.window.candidat_lbl
        self.assertTrue(combo.isHidden())
        self.assertTrue(label.isHidden())
        self.controller.matchingCandidates[self.component_id] = [
            CatalogMatch(self.first.id, self.child.recId, 'First', ('part_num',)),
            CatalogMatch(self.second.id, self.child.recId, 'Second', ('part_num',))]
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.assertFalse(combo.isHidden())
        self.assertFalse(label.isHidden())
        self.assertEqual(combo.count(), 2)
        combo.setCurrentIndex(combo.findData(self.second.id))
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.assertEqual(self.window.section_list.currentData(), self.child.recId)
        self.assertIn('Second', [self.controller.propertyModel.index(row, 1).data()
                                 for row in range(self.controller.propertyModel.rowCount())])
        self.assertEqual(self.repo.matches(self.project_id), {})
        self.controller.selectComponentById(None)
        self.assertTrue(combo.isHidden())
        self.assertTrue(label.isHidden())
        self.assertEqual(combo.count(), 0)

    def test_row_without_candidates_hides_only_candidate_controls(self):
        """Selecting an unmatched row hides the dropdown and caption, preserving the component table."""
        from ElData.ElDBDataParts import CatalogMatch
        self.controller.matchingCandidates[self.component_id] = [
            CatalogMatch(self.first.id, self.child.recId, 'First', ('part_num',))]
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.assertFalse(self.window.candidats_list.isHidden())
        self.controller.matchingCandidates[self.component_id] = []
        self.controller.selectComponent(self.controller.componentsModel.index(0, 0))
        self.assertTrue(self.window.candidats_list.isHidden())
        self.assertTrue(self.window.candidat_lbl.isHidden())
        self.assertEqual(self.window.candidats_list.count(), 0)
        self.assertFalse(self.window.prj_parts_all.isHidden())

    def test_missing_selection_and_replacement_confirmation(self):
        """Warn about absent choices and retain the existing link when replacement is rejected."""
        with mock.patch.object(QMessageBox, 'warning') as warning:
            self.window.p_link_cmd.click()
        warning.assert_called_once()
        self.repo.set_match(self.component_id, self.first.id)
        self.controller.refresh()
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.choose(self.second)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.second.id)

    def test_editor_shared_selector_can_veto_section_change(self):
        """Preserve pending header edits and restore the combo when a section change is cancelled."""
        dialog = HeaderEditDialog(self.window, self.factory)
        self.addCleanup(dialog.deleteLater)
        dialog.loadData(self.child.recId)
        self.assertEqual(dialog.ui.typesList.currentText(), 'Root / Child')
        dialog.pendingIcon = 'pending'
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Cancel):
            dialog.ui.typesList.setCurrentIndex(dialog.ui.typesList.findData(self.section.recId))
        self.assertEqual(dialog.currentTypeId, self.child.recId)
        self.assertEqual(dialog.ui.typesList.currentData(), self.child.recId)
        self.assertEqual(dialog.pendingIcon, 'pending')

    def test_candidates_require_confirmation_and_cleared_selection_warns(self):
        """Synchronize automatic candidates, ask before confirming, and reject cleared selections."""
        from ElData.ElDBDataParts import CatalogMatch
        self.controller.matchingCandidates[self.component_id] = [
            CatalogMatch(self.first.id, self.child.recId, 'First', ('part_num',))]
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.first.id)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as question:
            self.window.p_link_cmd.click()
        question.assert_called_once()
        self.assertEqual(self.repo.matches(self.project_id), {})
        self.window.prj_parts_all.clearSelection()
        with mock.patch.object(QMessageBox, 'warning') as warning:
            self.window.p_link_cmd.click()
        warning.assert_called_once()
        self.assertEqual(self.repo.matches(self.project_id), {})

    def test_switching_database_clears_catalog_cards_and_component(self):
        """Repopulate the shared selector without carrying IDs or cards into another database."""
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.choose(self.first)
        other = DBFactory(str(self.root / 'other.sqlite'))
        self.addCleanup(other.disconnect)
        other.appendType('Other', None, 3)
        self.window.ordersUi.setFactory(other)
        self.controller.setFactory(other)
        self.assertEqual(self.window.section_list.count(), 1)
        self.assertEqual(self.window.section_list.itemText(0), 'Other')
        self.assertEqual(self.window.section_list.currentIndex(), -1)
        self.assertEqual(self.controller.catalogModel.rowCount(), 0)
        self.assertEqual(self.controller.propertyModel.rowCount(), 0)
        self.assertIsNone(self.controller.selectedComponentId)
        self.assertTrue(self.window.candidats_list.isHidden())
        self.assertTrue(self.window.candidat_lbl.isHidden())


    def test_all_order_columns_translate_without_reloading_the_database(self):
        """Localize status and creation date in the order row while retaining selection.

        @return [None] Translation uses cached order metadata and never touches the unused table.
        """
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        self.window.languageManager.setLanguage('en')
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Shop', '', '')
        order_id = OrdersDataStore(self.factory.scheme).create(market_id, '00123')
        orders = self.window.ordersUi
        orders.refreshOrders(order_id)
        model = orders.ordersModel
        self.assertEqual(model.columnCount(), 6)
        self.assertEqual(model.item(0, 3).text(), 'In progress')
        english_date = model.item(0, 4).text()
        self.window.cur_order_tbl.setCurrentIndex(model.index(0, 4))
        with mock.patch.object(orders.ordersStore, 'orders', side_effect=AssertionError('Unexpected reload')):
            self.window.languageManager.setLanguage('ru')
        self.assertEqual(model.headerData(3, Qt.Orientation.Horizontal), 'Статус')
        self.assertNotEqual(model.item(0, 3).text(), 'In progress')
        self.assertNotEqual(model.item(0, 4).text(), english_date)
        selected = self.window.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        self.assertEqual(selected['id'], order_id)
        self.assertNotIn('order_detail_tbl', self.window.ordersUi.layouts)

    def test_order_splitter_and_translations_restore(self):
        """Restore each page independently, translate moved controls and save order width on exit.

        @return [None] Persist only initialized splitters, without writing during dragging.
        """
        self.config.set_value('order_right_width', 245, 'window')
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.show()
        app.processEvents()
        self.assertFalse(self.window._order_width_restored)
        self.window.close()
        self.assertEqual(self.config.get_value('order_right_width', 'window'), 245)
        self.window.show()
        self.window.view.setCurrentWidget(self.window.orders_tab)
        app.processEvents()
        app.processEvents()
        self.assertAlmostEqual(self.window.order_splitter.sizes()[1], 245, delta=1)
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(self.window.view.tabText(self.window.view.indexOf(self.window.orders_tab)), 'Заказы')
        self.assertEqual(self.window.view_order_cmd.text(), 'Просмотр заказа')
        self.assertEqual(self.window.order_complete_cmd.text(), 'Завершить заказ')
        with mock.patch.object(self.config, 'set_value', wraps=self.config.set_value) as updates:
            self.window.order_splitter.setSizes([700, 280])
            app.processEvents()
            expected = self.window.order_splitter.sizes()[1]
            self.assertEqual(self.config.get_value('order_right_width', 'window'), 245)
            self.window.close()
            self.assertEqual(sum(call.args[0] == 'order_right_width' for call in updates.call_args_list), 1)
        reopened = MainWindow(self.factory, self.config)
        self.addCleanup(reopened.languageManager.close)
        self.addCleanup(reopened.close)
        reopened.resize(self.window.size())
        reopened.show()
        reopened.view.setCurrentWidget(reopened.orders_tab)
        app.processEvents()
        app.processEvents()
        self.assertAlmostEqual(reopened.order_splitter.sizes()[1], expected, delta=1)


    def test_right_width_is_saved_and_restored(self):
        """Persist the actual right panel width and use it when the project tab first appears."""
        self.window.show()
        self.window.view.setCurrentWidget(self.window.project_tab)
        app.processEvents()
        self.window.project_split.setSizes([230, 400, 310])
        app.processEvents()
        width = self.window.project_split.sizes()[2]
        self.window.close()
        self.assertEqual(self.config.get_value('project_right_width', 'window'), width)
        self.window._project_width_restored = False
        self.window.show()
        self.window.restoreProjectWidth()
        app.processEvents()
        self.assertAlmostEqual(self.window.project_split.sizes()[2], width, delta=1)

    def test_search_reset_sort_and_reservation_controls(self):
        """Keep both searches independent, restore the sidebar on Reset and persist reservation state."""
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        header = self.child.refreshHeaders()['value']
        header['sort'] = True
        header.save()
        third = self.factory.createPart(self.child, {'part_num': 'Before', 'value': 10})
        self.controller.sectionSelector.select(self.child.recId)
        ids = [self.controller.catalogModel.index(row, 0).data(Qt.ItemDataRole.UserRole).id
               for row in range(self.controller.catalogModel.rowCount())]
        self.assertEqual(ids, [self.first.id, self.second.id, third.id])
        self.window.search_pattern.setText('Second')
        self.window.search_cmd.click()
        self.assertEqual(self.controller.catalogModel.rowCount(), 1)
        self.assertEqual(self.controller.catalogModel.index(0, 0).data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.window.searchStr.setText('First')
        self.window.searchBtn.click()
        self.assertEqual(self.controller.catalogModel.rowCount(), 1)
        self.assertEqual(self.controller.catalogModel.index(0, 0).data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.assertEqual(self.window.search_pattern.text(), 'Second')
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.first.id])
        self.window.reset_cmd.click()
        self.assertEqual(self.window.search_pattern.text(), '')
        self.assertEqual(self.window.searchStr.text(), 'First')
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.first.id])
        self.assertEqual(self.window.section_list.currentData(), self.section.recId)
        self.assertEqual(self.controller.catalogModel.rowCount(), 3)
        self.repo.set_match(self.component_id, self.first.id)
        self.window.reserve_cmd.click()
        self.assertTrue(self.factory.scheme.projectReserved(self.project_id))
        self.assertEqual(self.window.reserve_cmd.text(), 'Release reservations')
        self.assertTrue(self.window.p_link_cmd.isEnabled())
        self.assertEqual(self.factory.scheme.reservedQuantities(), {self.first.id: 1})
        self.window.reserve_cmd.click()
        self.assertFalse(self.factory.scheme.projectReserved(self.project_id))
        self.assertEqual(self.window.reserve_cmd.text(), 'Reserve parts')
        self.assertTrue(self.window.p_link_cmd.isEnabled())

    def test_reserved_catalog_column_can_resize_without_saving_a_stock_header(self):
        """Resize derived totals without indexing past physical stock fields or creating Headers rows."""
        from ElPartsTable import PARTS_COLUMN_COUNT
        self.window.partsTable.loadData(self.child)
        table = self.window.partsTable
        table.header.resizeSection(PARTS_COLUMN_COUNT, 140)
        table.saveHeaderWidth(PARTS_COLUMN_COUNT)
        self.assertNotIn(PARTS_COLUMN_COUNT, table.timestamp)
        self.assertEqual(table.tableModel.index(0, PARTS_COLUMN_COUNT).data(), 0)
        self.assertFalse(table.tableModel.setData(table.tableModel.index(0, PARTS_COLUMN_COUNT), 7))

    def test_catalog_search_button_and_enter_leave_project_state_unchanged(self):
        """Display catalog results locally and retain the other tab's query, card and component selection."""
        from PyQt6.QtTest import QTest
        self.window.view.setCurrentWidget(self.window.project_tab)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 1))
        self.window.search_pattern.setText('Second')
        self.window.search_cmd.click()
        self.window.parts_list.setCurrentIndex(self.controller.catalogModel.index(0, 0))
        selected_component = self.controller.selectedComponentId
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.partsTable.loadData(self.child)
        from ElPartsTable import DB_COLUMNS
        part_num_column = DB_COLUMNS.index('part_num') - 2
        self.window.partsTable.tableView.setColumnHidden(part_num_column, True)
        self.window.searchStr.setText('First')
        self.window.searchBtn.click()
        self.assertTrue(self.window.partsTable.searchMode)
        self.assertFalse(self.window.partsTable.tableView.isColumnHidden(part_num_column))
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.first.id])
        self.assertEqual(self.window.search_pattern.text(), 'Second')
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.assertEqual(self.controller.selectedComponentId, selected_component)
        self.window.searchStr.setText('Second')
        QTest.keyClick(self.window.searchStr, Qt.Key.Key_Return)
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.second.id])
        self.assertEqual(self.window.search_pattern.text(), 'Second')
        self.assertEqual(self.controller.selectedComponentId, selected_component)

    def test_project_search_button_and_enter_preserve_catalog_results(self):
        """Update only parts_list and leave Catalog text, model, selected stock and empty-result state intact."""
        from PyQt6.QtTest import QTest
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.searchStr.setText('First')
        self.window.searchBtn.click()
        catalog = self.window.partsTable.tableModel
        self.window.partsTable.tableView.setCurrentIndex(catalog.index(0, 0))
        selected = self.window.partsTable.tableView.currentIndex()
        self.window.view.setCurrentWidget(self.window.project_tab)
        self.window.search_pattern.setText('Second')
        self.window.search_cmd.click()
        self.assertIs(self.window.partsTable.tableModel, catalog)
        self.assertEqual(self.window.partsTable.tableView.currentIndex(), selected)
        self.assertEqual(self.window.searchStr.text(), 'First')
        self.assertEqual(self.controller.catalogModel.rowCount(), 1)
        self.assertEqual(self.controller.catalogModel.index(0, 0).data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.window.search_pattern.setText('missing search value')
        QTest.keyClick(self.window.search_pattern, Qt.Key.Key_Return)
        self.assertEqual(self.controller.catalogModel.rowCount(), 0)
        self.assertIs(self.window.partsTable.tableModel, catalog)
        self.assertEqual(self.window.searchStr.text(), 'First')
        self.assertEqual([part.id for part in catalog.parts], [self.first.id])
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.searchStr.setText('missing search value')
        self.window.searchBtn.click()
        self.assertEqual(self.window.partsTable.tableModel.rowCount(), 0)
        self.assertEqual(self.window.search_pattern.text(), 'missing search value')
        self.window.searchStr.clear()
        self.window.searchBtn.click()
        self.assertEqual(self.window.partsTable.tableModel.rowCount(), 2)
        self.assertEqual(self.controller.catalogModel.rowCount(), 0)

    def test_reservation_status_follows_state_language_reload_and_empty_selection(self):
        """Show reservation state, retranslate immediately and reload persisted changes."""
        self.assertEqual(self.window.d_reserv_status.text(), 'Not reserved')
        self.window.reserve_cmd.click()
        self.assertEqual(self.window.d_reserv_status.text(), 'Reserved')
        self.window.languageManager.setLanguage('ru')
        app.processEvents()
        self.assertEqual(self.window.d_reserv_status.text(), 'Зарезервировано')
        self.controller.refresh()
        self.assertEqual(self.window.d_reserv_status.text(), 'Зарезервировано')
        self.window.reserve_cmd.click()
        self.assertEqual(self.window.d_reserv_status.text(), 'Не зарезервировано')
        self.window.languageManager.setLanguage('en')
        app.processEvents()
        self.assertEqual(self.window.d_reserv_status.text(), 'Not reserved')
        project = self.controller.project
        self.controller.onProjectSelected(None)
        self.assertEqual(self.window.d_reserv_status.text(), '--')
        self.factory.scheme.setProjectReserved(project.id, True)
        self.controller.onProjectSelected(project)
        self.assertEqual(self.window.d_reserv_status.text(), 'Reserved')
