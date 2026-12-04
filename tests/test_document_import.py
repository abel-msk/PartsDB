"""Managed catalog attachments from native drops, browser URLs and clipboard payloads."""
import io
from email.message import Message
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest import mock

from PyQt6.QtCore import Qt, QMimeData, QUrl, QPointF, QModelIndex
from PyQt6.QtGui import QImage, QColor, QDragEnterEvent, QDropEvent, QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from ElConfig import ElConfig
from ElConstants import CONFIG_DOCUMENTS_PATH
from ElData.ElDBScheme import DBFactory, DOC_TYPE_PDF, DOC_TYPE_PNG, DOC_TYPE_URL
from ElMainWindow import MainWindow
from tests.qt_support import application

app = application()


class DocumentImportTests(unittest.TestCase):
    """Exercise attachment storage and native document-zone transfers on a disposable catalog.

    @attr factory [DBFactory] Temporary catalog; window [MainWindow] Actual document drop surface.
    @attr part [Part] Selected child-section card; root [Path] Temporary configuration directory.
    """

    def setUp(self):
        """Create a nested section, selected card and relative documents_path. @return [None] Register cleanup."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.factory = DBFactory(str(self.root / 'catalog.sqlite'))
        self.addCleanup(self.factory.disconnect)
        parent = self.factory.appendType('Диод', None, 5)
        self.section = self.factory.appendType('Шотки', parent, 5)
        self.part = self.factory.createPart(self.section, {'part_num': 'TEST-ATTACHMENT'})
        config = ElConfig()
        config.filename = str(self.root / 'test.conf')
        config.set_value('language', 'en')
        config.set_value(CONFIG_DOCUMENTS_PATH, 'documents')
        self.window = MainWindow(self.factory, config)
        self.addCleanup(self.window.languageManager.close)
        self.addCleanup(self.window.close)
        self.window.resize(1200, 850)
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.show()
        self.window.selectReceivedCatalogPart(self.part.id)
        self.controller = self.window.documentImporter
        self.folder = self.root / 'documents' / 'Диод' / 'Шотки'
        self.events()

    @staticmethod
    def events():
        """Dispatch retained transfers. @return [None] Process native drop and refresh callbacks."""
        for _ in range(5):
            app.processEvents()

    def documents(self, part=None):
        """Read persistent links. @param part [Part, None]. @return [list[tuple]] Attachment types and URIs."""
        part = part or self.part
        return self.factory.scheme.db.execute('SELECT type,uri FROM DATASHEETS WHERE part_id=? ORDER BY id',
                                              (part.id,)).fetchall()

    def importMime(self, mime):
        """Queue a transfer and await persistence. @param mime [QMimeData]. @return [None] Assert no error dialog."""
        with mock.patch('ElDocumentImport.QMessageBox.warning') as error:
            self.assertTrue(self.controller.queueMime(mime))
            self.events()
        error.assert_not_called()

    @staticmethod
    def response(data, content_type, url, filename=None):
        """Build an HTTP response double. @param data [bytes]; content_type [str]; url [str]; filename [str, None]."""
        response = io.BytesIO(data)
        response.headers = Message()
        response.headers['Content-Type'] = content_type
        if filename:
            response.headers['Content-Disposition'] = 'attachment; filename="' + filename + '"'
        response.geturl = lambda: url
        return response

    def test_native_file_drop_copies_under_full_section_path_without_duplicate_uri(self):
        """Copy a real file from native URL MIME and normalize duplicate text/URL representations."""
        original = self.root / 'Даташит test.pdf'
        original.write_bytes(b'%PDF-1.4 native drop')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(original))])
        mime.setText(original.as_uri())
        view = self.window.docListWidget
        point = view.viewport().rect().center()
        enter = QDragEnterEvent(point, Qt.DropAction.CopyAction, mime,
                               Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(view.viewport(), enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(point), Qt.DropAction.CopyAction, mime,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        with mock.patch('ElDocumentImport.QMessageBox.warning') as error:
            QApplication.sendEvent(view.viewport(), drop)
            self.assertTrue(drop.isAccepted())
            mime.clear()
            self.events()
        error.assert_not_called()
        destination = self.folder / original.name
        self.assertEqual(self.documents(), [(DOC_TYPE_PDF, str(destination))])
        self.assertEqual(destination.read_bytes(), original.read_bytes())
        self.assertTrue(original.is_file())
        self.assertEqual(view.count(), 1)

    def test_same_filename_does_not_overwrite_existing_document(self):
        """Preserve an earlier attachment when another file has the same name."""
        source = self.root / 'same.pdf'
        source.write_bytes(b'%PDF-first')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])
        self.importMime(mime)
        source.write_bytes(b'%PDF-second')
        self.importMime(mime)
        self.assertEqual((self.folder / 'same.pdf').read_bytes(), b'%PDF-first')
        self.assertEqual((self.folder / 'same-2.pdf').read_bytes(), b'%PDF-second')
        self.assertEqual(len(self.documents()), 2)

    def test_clipboard_image_uses_owned_pixels_and_retains_original_resolution(self):
        """Paste a bitmap through the connected shortcut without shrinking it to icon dimensions."""
        image = QImage(700, 510, QImage.Format.Format_ARGB32)
        image.fill(QColor('blue'))
        mime = QMimeData()
        mime.setImageData(image)
        QApplication.clipboard().setMimeData(mime)
        self.window.activateWindow()
        self.window.docListWidget.setFocus()
        self.events()
        with mock.patch('ElDocumentImport.QMessageBox.warning') as error:
            QTest.keySequence(self.window.docListWidget, QKeySequence(QKeySequence.StandardKey.Paste))
            QApplication.clipboard().clear()
            self.events()
        error.assert_not_called()
        document_type, uri = self.documents()[0]
        self.assertEqual(document_type, DOC_TYPE_PNG)
        saved = QImage(uri)
        self.assertEqual(saved.size(), image.size())
        self.assertEqual(saved.pixelColor(0, 0), QColor('blue'))

    def test_pdf_url_download_and_extensionless_endpoint_metadata(self):
        """Download PDFs, including extensionless URLs, and prevent header filenames escaping the section."""
        url = 'https://example.invalid/download?id=7'
        mime = QMimeData()
        mime.setText(url)
        responses = [self.response(b'', 'application/pdf', url),
                     self.response(b'%PDF-1.4 remote', 'application/pdf', url, '../../datasheet.pdf')]
        with mock.patch('ElDocumentImport.urllib.request.urlopen', side_effect=responses) as request:
            self.importMime(mime)
        self.assertEqual([call.args[0].get_method() for call in request.call_args_list], ['HEAD', 'GET'])
        self.assertEqual(self.documents(), [(DOC_TYPE_PDF, str(self.folder / 'datasheet.pdf'))])
        self.assertEqual((self.folder / 'datasheet.pdf').read_bytes(), b'%PDF-1.4 remote')

    def test_browser_image_html_and_page_url(self):
        """Download an HTML image source while keeping an ordinary page as a visible URL attachment."""
        image = QImage(23, 17, QImage.Format.Format_ARGB32)
        image.fill(QColor('red'))
        source = self.root / 'source.png'
        self.assertTrue(image.save(str(source)))
        mime = QMimeData()
        mime.setUrls([QUrl('https://example.invalid/product.html')])
        mime.setHtml('<img src="https://example.invalid/image?id=1">')
        with mock.patch('ElDocumentImport.urllib.request.urlopen', return_value=self.response(
                source.read_bytes(), 'image/png', 'https://example.invalid/image?id=1')):
            self.importMime(mime)
        self.assertEqual(self.documents()[0], (DOC_TYPE_PNG, str(self.folder / 'image.png')))
        page = 'https://example.invalid/product'
        mime = QMimeData()
        mime.setText(page)
        with mock.patch('ElDocumentImport.urllib.request.urlopen', return_value=self.response(b'', 'text/html', page)):
            self.importMime(mime)
        self.assertEqual(self.documents()[1], (DOC_TYPE_URL, page))
        self.assertEqual(self.window.docListWidget.count(), 2)
        with mock.patch('ElMainWindow.QtGui.QDesktopServices.openUrl', return_value=True) as browser:
            self.window.docListWidget.itemDoubleClicked.emit(self.window.docListWidget.item(1))
        browser.assert_called_once_with(QUrl(page))

    def test_switching_selected_card_keeps_original_transfer_target(self):
        """Attach a queued transfer to the original card even if selection changes before decoding."""
        source = self.root / 'target.pdf'
        source.write_bytes(b'%PDF original target')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])
        other = self.factory.createPart(self.section, {'part_num': 'OTHER'})
        self.assertTrue(self.controller.queueMime(mime))
        self.window.selectReceivedCatalogPart(other.id)
        self.events()
        self.assertEqual(len(self.documents()), 1)
        self.assertEqual(self.documents(other), [])
        self.assertEqual(self.window.docListWidget.count(), 0)

    def test_database_failure_removes_new_copy_and_preserves_original(self):
        """Clean up only the new managed file when attaching its database record fails."""
        source = self.root / 'failed.pdf'
        source.write_bytes(b'%PDF failed database')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])
        with mock.patch('ElDocumentImport.ElDBDataParts.attachDocument', side_effect=RuntimeError('Save failed')), \
                mock.patch('ElDocumentImport.QMessageBox.warning') as error, \
                self.assertLogs('ElDocumentImport', level='ERROR'):
            self.controller.queueMime(mime)
            self.events()
        error.assert_called_once()
        self.assertTrue(source.is_file())
        self.assertFalse((self.folder / source.name).exists())
        self.assertEqual(self.documents(), [])

    def test_window_close_discards_queued_document(self):
        """Do not access the database or create files from a transfer queued before the window closed."""
        source = self.root / 'closed.pdf'
        source.write_bytes(b'%PDF closed')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])
        self.assertTrue(self.controller.queueMime(mime))
        self.window.close()
        self.events()
        self.assertEqual(self.documents(), [])
        self.assertFalse(self.folder.exists())

    def test_database_switch_discards_pending_import(self):
        """Do not attach a pending source into another catalog that may reuse the same card IDs."""
        source = self.root / 'old-catalog.pdf'
        source.write_bytes(b'%PDF old catalog')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])
        other = DBFactory(str(self.root / 'other.sqlite'))
        self.addCleanup(other.disconnect)
        self.assertTrue(self.controller.queueMime(mime))
        self.window.factory = other
        try:
            self.events()
        finally:
            self.window.factory = self.factory
        self.assertEqual(self.documents(), [])
        self.assertFalse(self.folder.exists())

    def test_download_errors_and_limits_create_no_attachment_or_partial_file(self):
        """Report network and size failures without creating a database link or partial document."""
        mime = QMimeData()
        url = 'https://example.invalid/failed.pdf'
        mime.setText(url)
        with mock.patch('ElDocumentImport.urllib.request.urlopen', side_effect=urllib.error.URLError('Unavailable')), \
                mock.patch('ElDocumentImport.QMessageBox.warning') as error, \
                self.assertLogs('ElDocumentImport', level='ERROR'):
            self.controller.queueMime(mime)
            self.events()
        error.assert_called_once()
        with mock.patch('ElDocumentImport.DOCUMENT_DOWNLOAD_LIMIT', 10), \
                mock.patch('ElDocumentImport.urllib.request.urlopen', return_value=self.response(
                    b'%PDF-' + b'x' * 30, 'application/pdf', url)), \
                mock.patch('ElDocumentImport.QMessageBox.warning') as error, \
                self.assertLogs('ElDocumentImport', level='ERROR'):
            self.controller.queueMime(mime)
            self.events()
        error.assert_called_once()
        self.assertEqual(self.documents(), [])
        self.assertFalse(self.folder.exists())

    def test_empty_selection_and_plain_text_do_not_create_documents(self):
        """Ignore arbitrary clipboard text and explain paste when no card is selected."""
        mime = QMimeData()
        mime.setText('plain text ' * 10000)
        self.assertFalse(self.controller.canImport(mime))
        self.window.partsTable.tableView.setCurrentIndex(QModelIndex())
        with mock.patch('ElDocumentImport.QMessageBox.information') as info:
            self.controller.paste()
        info.assert_called_once()
        self.assertEqual(self.documents(), [])
