import socket
import os
import sys
import time

HOST = '127.0.0.1'
PORT = 8080 # Porta principal do servidor
BUFFER_SIZE = 1024 # Mesmo tamanho do server
SEPARATOR = "|"
TIMEOUT = 2.0

# Cria uma pasta única baseada no ID do processo (PID)
# Isso garante separabilidade se rodar múltiplos clientes na mesma máquina
CLIENT_ID = os.getpid()
CLIENT_FILES_DIR = f'client_{CLIENT_ID}_downloads'

if not os.path.exists(CLIENT_FILES_DIR):
    os.makedirs(CLIENT_FILES_DIR)

def send_reliable_packet(sock, addr, data):
    """
    Envia um pacote e espera por um ACK.
    Se der timeout, retransmite.
    """
    while True:
        try:
            sock.sendto(data, addr)
            sock.settimeout(TIMEOUT)
            ack, _ = sock.recvfrom(BUFFER_SIZE)
            if ack.decode() == "ACK":
                return True
        except socket.timeout:
            print(f"[TIMEOUT] Retransmitindo pacote...")
        except Exception as e:
            print(f"[ERRO ENVIO] {e}")
            return False

def upload_file(s, addr, filename):
    filepath = os.path.join(os.getcwd(), filename)

    if not os.path.exists(filepath):
        print(f"[UPLOAD] Arquivo '{filename}' não encontrado.")
        return
    
    # 1. Espera o servidor estar pronto na nova porta
    try:
        s.settimeout(TIMEOUT + 2)
        msg, _ = s.recvfrom(BUFFER_SIZE)
        if msg.decode() != "READY_TO_RECEIVE":
            print("[ERRO] Servidor não estava pronto.")
            return
    except socket.timeout:
        print("[ERRO] Timeout aguardando servidor iniciar upload.")
        return

    # 2. Inicia envio com Stop-and-Wait
    filesize = os.path.getsize(filepath)
    print(f"[UPLOAD] Enviando {filename} ({filesize} bytes)...")

    try:
        with open(filepath, "rb") as f:
            while True:
                bytes_read = f.read(BUFFER_SIZE)
                if not bytes_read:
                    # Fim do arquivo
                    send_reliable_packet(s, addr, b"END")
                    break
                
                # Envia pedaço e espera ACK
                if not send_reliable_packet(s, addr, bytes_read):
                    print("[ERRO] Falha na transmissão.")
                    return
        
        # Espera confirmação final de sucesso
        s.settimeout(TIMEOUT)
        final_msg, _ = s.recvfrom(BUFFER_SIZE)
        if final_msg.decode() == "SUCCESS":
            print(f"[UPLOAD] Sucesso!")
        else:
            print(f"[UPLOAD] Erro reportado pelo servidor: {final_msg.decode()}")

    except Exception as e:
        print(f"[ERRO UPLOAD] {e}")

def download_file(s, addr, filename):
    # O comando inicial já foi enviado no main, agora esperamos o header ou erro
    try:
        # Espera header: EXISTS|tamanho
        # Usamos loop aqui pois o pacote pode se perder e o servidor vai retransmitir
        s.settimeout(TIMEOUT + 2)
        max_attempts = 3
        attempt = 0
        while attempt < max_attempts:
            try:
                data, _ = s.recvfrom(BUFFER_SIZE)
                # Envia ACK imediatamente
                s.sendto("ACK".encode(), addr)
                break
            except socket.timeout:
                attempt += 1
                if attempt >= max_attempts:
                    print("[TIMEOUT] Servidor não respondeu após múltiplas tentativas.")
                    return
                print(f"[TIMEOUT] Aguardando resposta do servidor... (tentativa {attempt}/{max_attempts})")

        resp = data.decode()
        if resp.startswith("ERROR"):
            print(f"[DOWNLOAD] Erro: {resp.split(SEPARATOR)[1]}")
            return
        
        if resp.startswith("EXISTS"):
            filesize = int(resp.split(SEPARATOR)[1])
            print(f"[DOWNLOAD] Recebendo {filename} ({filesize} bytes)...")
            
            filepath = os.path.join(CLIENT_FILES_DIR, filename)
            bytes_received = 0
            
            with open(filepath, "wb") as f:
                while True:
                    try:
                        s.settimeout(TIMEOUT + 5)
                        chunk, _ = s.recvfrom(BUFFER_SIZE + 100)
                        
                        if chunk == b"END":
                            s.sendto("ACK".encode(), addr) # Confirma fim
                            break
                        
                        f.write(chunk)
                        bytes_received += len(chunk)
                        
                        # Confirma recebimento deste pacote
                        s.sendto("ACK".encode(), addr)
                        
                    except socket.timeout:
                        print("[TIMEOUT] Servidor parou de enviar.")
                        break
            
            if bytes_received == filesize:
                print(f"[DOWNLOAD] Salvo em: {filepath}")
            elif bytes_received > filesize:
                print(f"[AVISO] Recebido {bytes_received} bytes, esperado {filesize} bytes (possível retransmissão)")
                print(f"[DOWNLOAD] Salvo em: {filepath}")
            else:
                print(f"[DOWNLOAD] Arquivo incompleto. Recebido {bytes_received}/{filesize} bytes.")

    except Exception as e:
        print(f"[ERRO DOWNLOAD] {e}")

def list_files(s, addr):
    try:
        # Espera a lista (mecanismo confiável do lado do servidor)
        # O servidor vai mandar e esperar nosso ACK
        s.settimeout(TIMEOUT + 1)
        max_attempts = 3
        attempt = 0
        while attempt < max_attempts:
            try:
                data, _ = s.recvfrom(BUFFER_SIZE)
                s.sendto("ACK".encode(), addr) # Confirma recebimento
                break
            except socket.timeout:
                attempt += 1
                if attempt >= max_attempts:
                    print("[TIMEOUT] Servidor não respondeu.")
                    return
                print(f"Aguardando lista... (tentativa {attempt}/{max_attempts})")

        files = data.decode()
        print("\n--- Arquivos no Servidor ---")
        if files and files != "Nenhum arquivo armazenado":
            for f in files.split(";"):
                if ":" in f:
                    name, size = f.rsplit(":", 1)
                    size_int = int(size)
                    # Formatar tamanho
                    if size_int < 1024:
                        size_str = f"{size_int} B"
                    elif size_int < 1024 * 1024:
                        size_str = f"{size_int / 1024:.2f} KB"
                    else:
                        size_str = f"{size_int / (1024 * 1024):.2f} MB"
                    print(f"- {name} ({size_str})")
                else:
                    print(f"- {f}")
        else:
            print("Nenhum arquivo.")
        print("----------------------------\n")
        
    except Exception as e:
        print(f"[ERRO LIST] {e}")

def run_client():
    print(f"--- CLIENTE UDP INICIADO (PID: {CLIENT_ID}) ---")
    print(f"Pasta de download: {CLIENT_FILES_DIR}")
    
    # Socket UDP não tem "connect" persistente real, criamos o socket para envio
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    
    while True:
        try:
            command_line = input(">>> ").strip()
            if not command_line: continue
            
            parts = command_line.split()
            cmd = parts[0].upper()

            if cmd == "EXIT":
                break

            # Preparação do comando para enviar ao servidor principal (Porta 5000)
            server_addr = (HOST, PORT)
            msg_to_send = ""

            if cmd == "UPLOAD":
                if len(parts) < 2:
                    print("Uso: UPLOAD <arquivo>")
                    continue
                filename = parts[1]
                filepath = os.path.join(os.getcwd(), filename)
                if not os.path.exists(filepath):
                    print("Arquivo local não existe.")
                    continue
                filesize = os.path.getsize(filepath)
                msg_to_send = f"UPLOAD{SEPARATOR}{filename}{SEPARATOR}{filesize}"

            elif cmd == "DOWNLOAD":
                if len(parts) < 2:
                    print("Uso: DOWNLOAD <arquivo>")
                    continue
                filename = parts[1]
                msg_to_send = f"DOWNLOAD{SEPARATOR}{filename}"

            elif cmd == "LIST":
                msg_to_send = "LIST"
            
            else:
                print("Comando inválido.")
                continue

            # 1. Envia comando inicial para porta 5000
            s.sendto(msg_to_send.encode(), server_addr)

            # 2. Aguarda redirecionamento de porta (SWITCH_PORT)
            try:
                s.settimeout(TIMEOUT)
                data, _ = s.recvfrom(BUFFER_SIZE)
                decoded = data.decode()
                
                if decoded.startswith("SWITCH_PORT"):
                    new_port = int(decoded.split(SEPARATOR)[1])
                    new_addr = (HOST, new_port)
                    # print(f"[DEBUG] Redirecionado para porta {new_port}")
                    
                    # 3. Executa a ação na nova porta
                    if cmd == "UPLOAD":
                        upload_file(s, new_addr, filename)
                    elif cmd == "DOWNLOAD":
                        download_file(s, new_addr, filename)
                    elif cmd == "LIST":
                        list_files(s, new_addr)
                else:
                    print(f"[ERRO] Resposta inesperada do servidor: {decoded}")
                    
            except socket.timeout:
                print("[ERRO] Servidor não respondeu ao comando inicial.")

        except Exception as e:
            print(f"[ERRO FATAL] {e}")
            break
    
    s.close()

if __name__ == "__main__":
    run_client()