"""Fix register calls"""
import re

content = open('corepkg/runtime/_intent_handlers.py', encoding='utf-8').read()

lines = content.split('\n')
print('Line 81:', repr(lines[81]))
print('Line 82:', repr(lines[82]))

# Try different patterns
p1 = r'register\(SendTextIntent\)\n(async )?def _do_'
m1 = re.findall(p1, content)
print('Pattern 1 matches:', len(m1), m1[:2])

# Maybe there are spaces?
p2 = r'register\(SendTextIntent\)\s*\n\s*(async )?def _do_'
m2 = re.findall(p2, content)
print('Pattern 2 (with whitespace):', len(m2), m2[:2])

# Maybe the newline is \r\n?
p3 = r'register\(SendTextIntent\)\r?\n(async )?def _do_'
m3 = re.findall(p3, content)
print('Pattern 3 (with optional cr):', len(m3), m3[:2])

# Try raw match
idx = content.find('register(SendTextIntent)')
print('Found at index:', idx)
if idx >= 0:
    print('Next 50 chars:', repr(content[idx:idx+50]))
