"""Import catalog attachments from files, browser drags and clipboard MIME data."""
from email.message import Message
from html import unescape
from pathlib import Path
import mimetypes
import shutil
import urllib.parse
import urllib.request

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, QEvent, QTimer, QUrl, QMimeData, QBuffer, QIODevice
from PyQt6.QtGui import QShortcut, QKeySequence
from PyQt6.QtWidgets import QApplication, QAbstractItemView, QMenu, QMessageBox

import ElCommon
from ElConstants import (CONFIG_DOCUMENTS_PATH, DOCUMENTS_DIRECTORY, DOCUMENT_DOWNLOAD_TIMEOUT,
                         DOCUMENT_DOWNLOAD_LIMIT, DOCUMENT_IMAGE_SUFFIXES, DOCUMENT_HREF_RE,
                         IMG_SRC_RE, USER_AGENT)
from ElData import ElDBDataParts
from ElData.ElDBScheme import DOC_TYPE_URL, DOC_TYPE_PDF, DOC_TYPE_PNG, getTypeByExt
from ElWindowTexts import documentImportTexts, documentImportErrorText

logger = ElCommon.setLogger(__name__)


class DocumentImportController(QObject):
    """Own document-zone transfers, managed file storage and clipboard attachment actions.

    @attr window [MainWindow] Owner supplying active catalog, configuration and selected part.
    @attr view [QListWidget] Attachment list accepting external drops and clipboard paste.
    @attr pasteShortcut [QShortcut] Platform paste shortcut scoped to the document area.
    """

    def __init__(self, window):
        """Connect the attachment zone. @param window [MainWindow] Initialized catalog widgets."""
        super().__init__(window)
        self.window = window
        self.generation = 0
        self.closed = False
        self.view = window.docListWidget
        window.installEventFilter(self)
        self.view.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.view.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view.setAcceptDrops(True)
        self.view.viewport().setAcceptDrops(True)
        self.view.viewport().installEventFilter(self)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.contextMenu)
        self.pasteShortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Paste), self.view)
        self.pasteShortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.pasteShortcut.activated.connect(self.paste)
        logger.debug('Document zone initialized: external drops and clipboard paste enabled')

    @staticmethod
    def sources(mime):
        """Collect unique transferable file/page URLs, including browser HTML and plain URL text.

        @param mime [QMimeData] Clipboard or external drag payload.
        @return [tuple[list[str], list[str]]] Ordinary sources and HTML image sources.
        """
        urls = [url.toString() for url in mime.urls()]
        if mime.hasText():
            for line in mime.text().splitlines():
                line = line.strip()
                if line.startswith(('file://', 'http://', 'https://', 'data:image/')):
                    urls.append(line)
                else:
                    try:
                        if line and Path(line).is_file():
                            urls.append(line)
                    except (OSError, ValueError):
                        pass
        html = mime.html() if mime.hasHtml() else ''
        base = next((source for source in urls if source.startswith(('http://', 'https://'))), '')
        images = [urllib.parse.urljoin(base, unescape(match.group(2))) for match in IMG_SRC_RE.finditer(html)]
        images = [source for source in images if source.startswith(('http://', 'https://', 'data:image/'))]
        urls.extend(unescape(match.group(2)) for match in DOCUMENT_HREF_RE.finditer(html)
                    if match.group(2).startswith(('http://', 'https://', 'file://')))
        def unique(values):
            """Deduplicate encoded/decoded URLs. @param values [list[str]]. @return [list[str]] Sources."""
            result = {}
            for source in values:
                url = QUrl(source)
                if url.isLocalFile():
                    url = QUrl.fromLocalFile(str(Path(url.toLocalFile()).expanduser().resolve()))
                elif not url.scheme():
                    url = QUrl.fromLocalFile(str(Path(source).expanduser().resolve()))
                result.setdefault(url.toString(QUrl.ComponentFormattingOption.FullyEncoded), source)
            return list(result.values())
        return unique(urls), unique(images)

    @classmethod
    def canImport(cls, mime):
        """Recognize supported MIME content. @param mime [QMimeData]. @return [bool] Usable transfer."""
        if mime is None:
            return False
        urls, images = cls.sources(mime)
        return mime.hasImage() or bool(urls or images)

    def eventFilter(self, watched, event):
        """Handle native external transfers in the document viewport.

        @param watched [QObject] Attachment viewport; event [QEvent] Incoming view event.
        @return [bool] Consume document drag events; leave other events untouched.
        """
        if sip.isdeleted(self.view):
            return False
        if watched is self.window:
            if event.type() == QEvent.Type.Close:
                self.closed = True
                self.generation += 1
            elif event.type() == QEvent.Type.Show:
                self.closed = False
            return False
        if watched is not self.view.viewport() or event.type() not in (
                QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return super().eventFilter(watched, event)
        valid = (event.source() is None and self.window.partsTable.getSelected() is not None
                 and self.canImport(event.mimeData()))
        if not valid:
            event.ignore()
            return True
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if event.type() == QEvent.Type.Drop:
            self.queueMime(event.mimeData())
        return True

    def contextMenu(self, point):
        """Offer attachment paste. @param point [QPoint] Context menu location in the document list."""
        menu = QMenu(self.view)
        action = menu.addAction(documentImportTexts()['paste'])
        action.setEnabled(self.window.partsTable.getSelected() is not None
                          and self.canImport(QApplication.clipboard().mimeData()))
        action.triggered.connect(self.paste)
        menu.exec(self.view.viewport().mapToGlobal(point))

    def paste(self):
        """Import clipboard data into the selected part. @return [None] Retain owned MIME before returning."""
        if self.window.partsTable.getSelected() is None:
            QMessageBox.information(self.window, documentImportTexts()['title'], documentImportTexts()['select'])
            return
        self.queueMime(QApplication.clipboard().mimeData())

    def queueMime(self, mime):
        """Capture the original part and own the transfer before the native event releases its data.

        @param mime [QMimeData] Browser, file-manager or clipboard content.
        @return [bool] True when a supported transfer is scheduled for the original part.
        """
        part = self.window.partsTable.getSelected()
        if self.closed or part is None or not self.canImport(mime):
            logger.debug('Document import skipped: selected=%s supported=%s', part is not None, self.canImport(mime))
            return False
        factory = self.window.factory
        owned = ElCommon.copyMimeData(mime)
        generation = self.generation
        logger.debug('Scheduling document import: part=%s formats=%s', part.id, owned.formats())
        QTimer.singleShot(0, lambda: self.applyMime(factory, part, owned, generation))
        return True

    def queueSource(self, source):
        """Import a file-dialog selection through the same managed storage pipeline.

        @param source [str] Local path or HTTP(S) URL.
        @return [bool] Whether the selected source was scheduled.
        """
        mime = QMimeData()
        url = QUrl(source)
        mime.setUrls([url if url.scheme() in ('http', 'https', 'file') else QUrl.fromLocalFile(source)])
        return self.queueMime(mime)

    def folder(self, factory, part):
        """Create the configured document root and the part's actual root-to-leaf section folders.

        @param factory [DBFactory] Captured catalog; part [Part] Original destination card.
        @return [Path] Absolute managed section directory, contained inside documents_path.
        """
        configured = self.window.config.get_value(CONFIG_DOCUMENTS_PATH)
        if configured:
            root = Path(str(configured)).expanduser()
            if not root.is_absolute():
                filename = getattr(self.window.config, 'filename', '')
                root = (Path(filename).expanduser().resolve().parent if filename else Path(factory.dataPath)) / root
        else:
            root = Path(ElCommon.configuredDataPath(self.window.config, factory.dataPath)) / DOCUMENTS_DIRECTORY
        root = root.resolve()
        names = [str(name).replace('/', '_').replace('\\', '_').replace('\x00', '_').strip()
                 for name in ElDBDataParts.sectionNames(factory, part['type_id'])]
        names = [name if name not in ('', '.', '..') else 'section' for name in names]
        destination = root.joinpath(*names).resolve()
        if not destination.is_relative_to(root):
            raise ValueError('Document folder is outside documents_path')
        destination.mkdir(parents=True, exist_ok=True)
        logger.debug('Document storage resolved: root=%s section=%s', root, destination)
        return destination

    @staticmethod
    def filename(value, fallback='document'):
        """Keep a safe basename. @param value [str]; fallback [str]. @return [str] Local filename."""
        name = Path(urllib.parse.unquote(str(value or '')).replace('\\', '/')).name.replace('\x00', '').strip()
        return name if name not in ('', '.', '..') else fallback

    def writeBytes(self, folder, filename, data):
        """Write imported bytes without overwriting an existing document.

        @param folder [Path]; filename [str] Suggested basename; data [bytes] Complete document.
        @return [Path] Newly written unique local file, removed if writing fails.
        """
        name = Path(self.filename(filename))
        path = Path(ElCommon.uniquePath(str(folder), name.stem, name.suffix))
        created = False
        try:
            with path.open('xb') as output:
                created = True
                output.write(data)
        except Exception:
            if created:
                path.unlink(missing_ok=True)
            raise
        return path

    def copyFile(self, factory, part, source):
        """Copy a local document into its managed section directory, preserving the original.

        @param factory [DBFactory]; part [Part]; source [Path] Local file.
        @return [tuple[Path, bool]] Destination and whether a new file was created.
        """
        source = source.expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(str(source))
        folder = self.folder(factory, part)
        if source.parent == folder:
            return source, False
        target = Path(ElCommon.uniquePath(str(folder), source.stem, source.suffix))
        created = False
        try:
            with source.open('rb') as input_file, target.open('xb') as output:
                created = True
                shutil.copyfileobj(input_file, output)
        except Exception:
            if created:
                target.unlink(missing_ok=True)
            raise
        logger.debug('Document copied: source=%s destination=%s', source, target)
        return target, True

    @staticmethod
    def remoteType(headers):
        """Classify downloadable response metadata. @param headers [Message]. @return [str] MIME type."""
        return headers.get_content_type().lower()

    def remoteFile(self, factory, part, url, image_hint=False):
        """Download PDF/images and keep ordinary browser pages as web links.

        @param factory [DBFactory]; part [Part]; url [str] HTTP(S) URL; image_hint [bool] HTML image source.
        @return [tuple[str, int, bool]] Stored URI, document type and created-file flag.
        """
        suffix = Path(urllib.parse.urlsplit(url).path).suffix.lower()
        known = suffix == '.pdf' or suffix in DOCUMENT_IMAGE_SUFFIXES or image_hint
        if not known:
            if suffix in ('.html', '.htm'):
                return url, DOC_TYPE_URL, False
            try:
                request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT}, method='HEAD')
                with urllib.request.urlopen(request, timeout=DOCUMENT_DOWNLOAD_TIMEOUT) as response:
                    content_type = self.remoteType(response.headers)
                if content_type != 'application/pdf' and not content_type.startswith('image/'):
                    return url, DOC_TYPE_URL, False
            except Exception:
                logger.debug('URL kept as a page link: metadata unavailable url=%s', url, exc_info=True)
                return url, DOC_TYPE_URL, False
        request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        logger.debug('Downloading document: url=%s', url)
        with urllib.request.urlopen(request, timeout=DOCUMENT_DOWNLOAD_TIMEOUT) as response:
            data = response.read(DOCUMENT_DOWNLOAD_LIMIT + 1)
            content_type = self.remoteType(response.headers)
            disposition = Message()
            disposition['Content-Disposition'] = response.headers.get('Content-Disposition', '')
            suggested = disposition.get_filename() or Path(urllib.parse.urlsplit(response.geturl()).path).name
        if len(data) > DOCUMENT_DOWNLOAD_LIMIT:
            raise ValueError('Document is too large')
        if data.lstrip().startswith(b'%PDF-'):
            extension, document_type = '.pdf', DOC_TYPE_PDF
        else:
            from PyQt6.QtGui import QImage
            image = QImage()
            if not image.loadFromData(data):
                raise ValueError('The URL is not a PDF or an image')
            if data.startswith(b'\x89PNG\r\n\x1a\n'):
                extension = '.png'
            elif data.startswith(b'\xff\xd8'):
                extension = '.jpg'
            else:
                extension = (mimetypes.guess_extension(content_type) if content_type.startswith('image/') else None)
                extension = extension or (suffix if suffix in DOCUMENT_IMAGE_SUFFIXES else '.png')
            document_type = getTypeByExt('document' + extension)
        suggested = self.filename(suggested, ElCommon.iconFileName(part['part_num']) + extension)
        if Path(suggested).suffix.lower() != extension:
            suggested = Path(suggested).stem + extension
        path = self.writeBytes(self.folder(factory, part), suggested, data)
        logger.debug('Document downloaded: url=%s destination=%s bytes=%s', url, path, len(data))
        return str(path), document_type, True

    def storeImage(self, factory, part, image):
        """Store a browser/clipboard image at its original resolution through existing safe image helpers.

        @param factory [DBFactory]; part [Part]; image [QImage] Owned transfer pixels.
        @return [tuple[str, int, bool]] Local PNG attachment metadata.
        """
        image = ElCommon.ownedImage(image)
        if image is None:
            raise ValueError('The clipboard does not contain an image')
        image = ElCommon.plainImage(image)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, 'PNG'):
            raise ValueError('Cannot save document image')
        path = self.writeBytes(self.folder(factory, part), ElCommon.iconFileName(part['part_num']) + '.png',
                               bytes(buffer.data()))
        buffer.close()
        return str(path), DOC_TYPE_PNG, True

    def storeSource(self, factory, part, source, image_hint=False):
        """Resolve an individual transfer source.

        @param factory [DBFactory]; part [Part]; source [str]; image_hint [bool] Browser HTML image source.
        @return [tuple[str, int, bool]] Attachment URI, type and newly-created-file flag.
        """
        url = QUrl(source)
        if url.isLocalFile() or not url.scheme():
            path, created = self.copyFile(factory, part, Path(url.toLocalFile() if url.isLocalFile() else source))
            return str(path), getTypeByExt(str(path)), created
        if source.startswith('data:image/'):
            return self.storeImage(factory, part, ElCommon.imageFromUrl(source))
        if url.scheme() in ('http', 'https'):
            return self.remoteFile(factory, part, source, image_hint)
        raise ValueError('Unsupported document URL')

    def attach(self, part, stored):
        """Attach a stored source and remove only a newly created copy if the database write fails.

        @param part [Part] Original card; stored [tuple[str, int, bool]] Managed source metadata.
        @return [Document] Saved attachment.
        """
        uri, document_type, created = stored
        try:
            document = ElDBDataParts.attachDocument(part, uri, document_type)
        except Exception:
            if created:
                Path(uri).unlink(missing_ok=True)
            raise
        logger.debug('Document attached: part=%s document=%s uri=%s', part.id, document.id, uri)
        return document

    def applyMime(self, factory, part, mime, generation=None):
        """Import retained MIME into its original card and refresh only that card's visible documents.

        @param factory [DBFactory] Captured catalog; part [Part] Captured target; mime [QMimeData] Owned payload.
        @param generation [int, None] Captured window lifecycle; None uses the current live window.
        @return [None] Report errors with traceback; database switches discard pending imports.
        """
        if (sip.isdeleted(self) or self.closed or self.window.factory is not factory
                or (generation is not None and generation != self.generation)):
            logger.debug('Document import discarded: controller closed or database changed')
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        error = None
        try:
            urls, images = self.sources(mime)
            local = any(QUrl(source).isLocalFile() or not QUrl(source).scheme() for source in urls)
            pdf = any(Path(urllib.parse.urlsplit(source).path).suffix.lower() == '.pdf' for source in urls)
            if mime.hasImage() and not local and not pdf:
                self.attach(part, self.storeImage(factory, part, mime.imageData()))
            else:
                sources = urls if local or pdf else images or urls
                for source in sources:
                    self.attach(part, self.storeSource(factory, part, source, source in images))
            logger.debug('Document import completed: part=%s', part.id)
        except Exception as exc:
            logger.exception('Document import failed: part=%s', part.id)
            error = exc
        finally:
            try:
                selected = self.window.partsTable.getSelected()
                if selected is not None and selected.id == part.id:
                    ElDBDataParts.reloadDocuments(selected)
                    widget = self.window.partsTable.iconsListWidget
                    widget.clear()
                    widget.load(selected)
            except Exception as exc:
                logger.exception('Document list refresh failed: part=%s', part.id)
                error = error or exc
            finally:
                QApplication.restoreOverrideCursor()
        if error is not None:
            QMessageBox.warning(self.window, documentImportTexts()['title'], documentImportErrorText(str(error)))
