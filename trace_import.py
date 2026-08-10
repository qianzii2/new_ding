import sys
orig_import = __builtins__.__import__

def trace_import(name, *args, **kwargs):
    if 'corepkg' in name or 'intent' in name or 'sender' in name:
        print('IMPORT:', name)
    return orig_import(name, *args, **kwargs)

__builtins__.__import__ = trace_import

try:
    from corepkg.runtime import _intent_handlers as _handlers
    print('SUCCESS')
except RecursionError as e:
    print('RecursionError!')
    import traceback
    traceback.print_exc()
