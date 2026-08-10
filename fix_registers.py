"""Fix register calls in _intent_handlers.py"""
import re

content = open('corepkg/runtime/_intent_handlers.py', encoding='utf-8').read()

# Pattern: register(ClassName) followed by async def _do_XXX(
# We need: register(ClassName)(async def _do_XXX(...)):
pattern = r'register(([A-Za-z]+Intent))\n(async )?def (_do_[a-z_]+)(\([^)]*\))'

def replacer(m):
    cls_name = m.group(1)
    async_kw = m.group(3) or ''
    func_name = m.group(4)
    params = m.group(5)
    return f'register({cls_name})({async_kw}def {func_name}{params}:'

new_content = re.sub(pattern, replacer, content)

# Count old and new patterns
old_count = len(re.findall(r'register\([A-Za-z]+Intent\)\n(async )?def _do_', content))
new_count = len(re.findall(r'register\([A-Za-z]+Intent\)\((?:async )?def _do_', new_content))
print(f'Old patterns: {old_count}, New patterns: {new_count}')

# Verify a few lines
for i, line in enumerate(new_content.split('\n')):
    if 'register(' in line and '_do_' not in line:
        print(f'  {i+1}: {line}')

open('corepkg/runtime/_intent_handlers.py', 'w', encoding='utf-8').write(new_content)
print('Done')
