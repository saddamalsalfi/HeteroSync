"""Ephemeral loopback TLS experiment. Does not touch a database or public network."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile

def experiment():
    with tempfile.TemporaryDirectory() as td:
        key,crt = (str(Path(td)/x) for x in ('key.pem','cert.pem'))
        # This loopback fixture must not require a system-wide openssl.cnf.
        config = Path(td) / 'openssl.cnf'
        config.write_text('[req]\ndistinguished_name=dn\n[dn]\n', encoding='ascii')
        subprocess.run(['openssl','req','-config',str(config),'-x509','-newkey','rsa:2048','-nodes','-days','1',
            '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost',
            '-keyout',key,'-out',crt],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.minimum_version=ssl.TLSVersion.TLSv1_2
        server.load_cert_chain(crt,key)
        def once(trusted,name):
            client=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            client.minimum_version=ssl.TLSVersion.TLSv1_2
            if trusted:
                client.load_verify_locations(crt)
            with closing(socket.socket()) as listener:
                listener.bind(('127.0.0.1',0))
                listener.listen()
                listener.settimeout(5)
                def serve():
                    try:
                        conn,_=listener.accept()
                        with conn, server.wrap_socket(conn,server_side=True) as channel:
                            channel.sendall(b'X')
                    except ssl.SSLError:
                        return
                with ThreadPoolExecutor(1) as pool:
                    job=pool.submit(serve)
                    try:
                        with socket.create_connection(listener.getsockname(),timeout=5) as s:
                            with client.wrap_socket(s,server_hostname=name) as secure:
                                if secure.recv(1)!=b'X':
                                    raise RuntimeError('no payload')
                                return secure.version()
                    except ssl.SSLCertVerificationError:
                        return 'rejected'
                    finally:
                        job.result()
        return dict(valid=once(True,'localhost'),wrong_host=once(True,'other.test'),
                    untrusted=once(False,'localhost'))
