"""Debug and fix register calls"""
import re

content = open('corepkg/runtime/_intent_handlers.py', encoding='utf-8').read()

# Show lines around line 80
lines = content.split('\n')
print('Lines 79-84:')
for i in range(78, 85):
    print(f'  {i+1}: {repr(lines[i])}')

# Try simpler pattern
pattern = r'register\(SendTextIntent\)\n(async )?def _do_'
matches = re.findall(pattern, content)
print(f'Simple pattern matches: {len(matches)}')

# Try to see what the file actually has
at_line = lines[80]
print(f'Line 81 content: {repr(at_line)}')
print(f'Has register: {"register" in at_line}')
print(f'Char codes: {[ord(c) for c in at_line[:20]]}')
