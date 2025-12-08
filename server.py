import socket
import threading
import os
import time

HOST = '0.0.0.0' 
PORT = 8080
BUFFER_SIZE = 1024 
SEPARATOR = "|"
STORAGE_DIR = 'server_files'
TIMEOUT = 2.0 

if not os.path.exists(STORAGE_DIR):
    os.makedirs(STORAGE_DIR)

def send_reliable_packet(sock, addr, data):
    while True:
        try:
            sock.sendto(data, addr)
            sock.settimeout(TIMEOUT)
            ack, _ = sock.recvfrom(BUFFER_SIZE)
            if ack.decode() == "ACK":
                return True
        except socket.timeout:
            print(f"[TIMEOUT] Retransmitindo pacote para {addr}")
        except Exception as e:
            print(f"[ERRO ENVIO] {e}")
            return False

def handle_upload_udp(sock, addr, filename, filesize):
    # Validação de segurança
    if filesize <= 0 or filesize > 100 * 1024 * 1024:  # Máximo 100MB
        sock.sendto("ERROR|Tamanho de arquivo inválido".encode(), addr)
        return
    
    filepath = os.path.join(STORAGE_DIR, filename)
    
    sock.sendto("READY_TO_RECEIVE".encode(), addr)

    try:
        with open(filepath, "wb") as f:
            bytes_received = 0
            while bytes_received < filesize:
                try:
                    sock.settimeout(TIMEOUT + 8) 
                    data, client_addr = sock.recvfrom(BUFFER_SIZE + 100)
                    
                    if client_addr != addr: continue 
                    
                    if data == b"END": 
                        sock.sendto("ACK_END".encode(), addr)
                        break

                    f.write(data)
                    bytes_received += len(data)
                    
                    sock.sendto("ACK".encode(), addr)
                    
                except socket.timeout:
                    print(f"[TIMEOUT UPLOAD] Cliente parou de enviar.")
                    break
        
        print(f"[UPLOAD] Arquivo {filename} recebido com sucesso de {addr}")
        sock.sendto("SUCCESS".encode(), addr)
        
    except Exception as e:
        print(f"[ERRO - UPLOAD] {e}")
        sock.sendto("ERROR".encode(), addr)

def handle_download_udp(sock, addr, filename):
    filepath = os.path.join(STORAGE_DIR, filename)

    if os.path.exists(filepath):
        filesize = os.path.getsize(filepath)
        header = f"EXISTS{SEPARATOR}{filesize}".encode()
        if not send_reliable_packet(sock, addr, header):
            return

        try:
            with open(filepath, "rb") as f:
                while True:
                    bytes_read = f.read(BUFFER_SIZE)
                    if not bytes_read:
                        send_reliable_packet(sock, addr, b"END")
                        break
                    
                    if not send_reliable_packet(sock, addr, bytes_read):
                        print(f"[ERRO] Falha ao enviar pacote para {addr}")
                        break
            
            print(f"[DOWNLOAD] Arquivo {filename} enviado para {addr}")
        except Exception as e:
            print(f"[ERRO DOWNLOAD] {e}")
    else:
        sock.sendto(f"ERROR{SEPARATOR}Arquivo não encontrado".encode(), addr)

def handle_list_udp(sock, addr):
    try:
        files = os.listdir(STORAGE_DIR)
        if files:
            # Formato: nome:tamanho;nome:tamanho
            files_info = []
            for f in files:
                filepath = os.path.join(STORAGE_DIR, f)
                filesize = os.path.getsize(filepath)
                files_info.append(f"{f}:{filesize}")
            files_str = ";".join(files_info)
        else:
            files_str = "Nenhum arquivo armazenado"
        send_reliable_packet(sock, addr, files_str.encode())
    except Exception as e:
        sock.sendto(f"Erro ao listar: {e}".encode(), addr)

def client_thread(initial_data, client_addr, main_server_socket):
    """
    Cria um socket dedicado para este cliente (Handover)
    para evitar colisão de pacotes na porta principal.
    """
    thread_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    thread_sock.bind((HOST, 0))
    new_port = thread_sock.getsockname()[1]
    
    print(f"[NOVA SESSÃO] Cliente {client_addr} redirecionado para porta {new_port}")

    try:
        # Usa o socket principal passado como parâmetro
        msg = f"SWITCH_PORT{SEPARATOR}{new_port}"
        main_server_socket.sendto(msg.encode(), client_addr)
    except Exception as e:
        print(f"[ERRO SWITCH_PORT] {e}")
        thread_sock.close()
        return

    try:
        data = initial_data.decode()
        cmd_parts = data.split(SEPARATOR)
        cmd = cmd_parts[0]

        if cmd == 'UPLOAD':
            filename = os.path.basename(cmd_parts[1])
            filesize = int(cmd_parts[2])
            handle_upload_udp(thread_sock, client_addr, filename, filesize)
        
        elif cmd == 'DOWNLOAD':
            filename = os.path.basename(cmd_parts[1])
            handle_download_udp(thread_sock, client_addr, filename)
        
        elif cmd == 'LIST':
            handle_list_udp(thread_sock, client_addr)

    except Exception as e:
        print(f"[ERRO THREAD] {e}")
    finally:
        thread_sock.close()
        print(f"[FIM SESSÃO] {client_addr} finalizado.")

def start():
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind((HOST, PORT))
    print(f"[OUVINDO UDP] Servidor rodando em {HOST}:{PORT}")

    while True:
        try:
            data, addr = server.recvfrom(1024)
            
            t = threading.Thread(target=client_thread, args=(data, addr, server))
            t.start()
            print(f"[DESPACHO] Comando de {addr} delegado para thread.")
            
        except Exception as e:
            print(f"[ERRO MAIN] {e}")

if __name__ == "__main__":
    start()