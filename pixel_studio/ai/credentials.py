"""Optional per-user credential storage; never write a plaintext API key."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


class CredentialError(OSError):
    pass


class CredentialStore:
    def __init__(self, path: Path, *, service='OpenAI', filename='openai-key.dpapi'):
        self.path = path.with_name(filename)
        self.service = service

    @property
    def available(self):
        return sys.platform == 'win32' or bool(sys.platform.startswith('linux') and shutil.which('secret-tool'))

    def _secret_tool(self, command, secret=None):
        args = ['secret-tool', command]
        if command == 'store':
            args.append(f'--label=Pixel Matrix Studio {self.service}')
        args.extend(('application', 'PixelMatrixStudio', 'service', self.service))
        try:
            return subprocess.run(args, input=secret, text=True, capture_output=True,
                                  timeout=3 if command == 'lookup' else 15, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise CredentialError('Системное хранилище ключей недоступно.') from exc

    @staticmethod
    def _dpapi(data, decrypt=False):
        import ctypes
        from ctypes import wintypes

        class DataBlob(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD),
                        ('pbData', ctypes.POINTER(ctypes.c_ubyte))]

        crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        buffer = ctypes.create_string_buffer(data)
        source = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
        destination = DataBlob()
        crypt = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
        crypt.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p if decrypt else wintypes.LPCWSTR,
                          ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                          ctypes.POINTER(DataBlob)]
        crypt.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        description = None if decrypt else 'Pixel Matrix Studio'
        if not crypt(ctypes.byref(source), description, None, None, None, 1, ctypes.byref(destination)):
            raise CredentialError('Windows не смог защитить или прочитать API-ключ.')
        try:
            return ctypes.string_at(destination.pbData, destination.cbData)
        finally:
            kernel32.LocalFree(destination.pbData)

    def load(self, *, strict=False):
        try:
            if sys.platform == 'win32':
                return self._dpapi(self.path.read_bytes(), decrypt=True).decode('utf-8')
            if self.available:
                result = self._secret_tool('lookup')
                if result.returncode == 0:
                    return result.stdout.strip()
                if strict and (result.returncode != 1 or result.stderr.strip()):
                    raise CredentialError('Системное хранилище недоступно.')
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            if strict:
                raise CredentialError('Не удалось прочитать системное хранилище.') from None
        return ''

    def save(self, key):
        if not key:
            self.clear()
            return
        if sys.platform == 'win32':
            encrypted = self._dpapi(key.encode('utf-8'))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_path = tempfile.mkstemp(dir=self.path.parent)
            temporary = Path(raw_path)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(encrypted)
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)
        elif self.available:
            if self._secret_tool('store', key).returncode != 0:
                raise CredentialError('Не удалось сохранить ключ в системном хранилище.')
        else:
            raise CredentialError('Системное хранилище ключей недоступно.')

    def clear(self):
        if sys.platform == 'win32':
            self.path.unlink(missing_ok=True)
        elif self.available:
            result = self._secret_tool('clear')
            if result.returncode not in (0, 1):
                raise CredentialError('Не удалось удалить сохранённый ключ.')
