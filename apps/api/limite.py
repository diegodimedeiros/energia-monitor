from django.core.cache import cache


def contar_chamadas(chave, janela_segundos) -> int:
    """Incremento atômico no Redis (compartilhado entre os workers do
    Gunicorn): ler e depois gravar deixaria chamadas simultâneas lerem o
    mesmo valor. Devolve quantas chamadas a chave já teve na janela."""
    cache.add(chave, 0, timeout=janela_segundos)
    try:
        return cache.incr(chave)
    except ValueError:  # chave venceu entre o add e o incr
        cache.add(chave, 1, timeout=janela_segundos)
        return 1
