import os,sys,json
from browser import pages_site, wait_for_runtimes, elisp, repl
from browser_ty import source,key,screen,wait
from playwright.sync_api import sync_playwright,expect
with pages_site() as (site,server),sync_playwright() as p:
 b=p.chromium.launch(executable_path=os.environ['SOMA_CHROMIUM'])
 try:
  page=b.new_page(viewport={'width':1600,'height':1000});page.on('pageerror',lambda e:print('PAGE ERROR',e,flush=True))
  page.goto(site,wait_until='domcontentloaded');f=wait_for_runtimes(page)
  source(f,'import numpy as np\nnp.')
  ed=f.locator('.xterm-helper-textarea');ed.focus();ed.press_sequentially('linsp')
  expect(page.locator('#ty-status')).to_have_text('ty · ready',timeout=30000)
  wait(f,'np.linspace',timeout=12000)
  print('PASS asynchronous visible API preview',flush=True)
  key(f,'Tab')
  elisp(f,'(message "ty-source-equal=%s" (equal (buffer-string) "import numpy as np\\nnp.linspace"))')
  wait(f,'ty-source-equal=t')
  print('PASS preview acceptance modifies real buffer',flush=True)
  text='import numpy as np\nx = np.linspace(0, 1, 8)\n'
  source(f,text,text.index('linspace')+3)
  key(f,'Alt+Period')
  wait(f,'source excerpt beginning at line')
  wait(f,'numpy/_core/function_base.py')
  print('PASS NumPy definition source navigation',flush=True)
  elisp(f,'(progn (switch-to-buffer "experiment.py") (delete-other-windows) (with-temp-file "/home/user/helper.py" (insert "def twice(x: int) -> int:\\n    return 2*x\\n")) (message "ty-helper-created"))')
  wait(f,'ty-helper-created')
  text='from helper import twice\nv = twice(4)\n'
  source(f,text,text.index('twice(4)')+3)
  key(f,'Alt+Period')
  wait(f,'helper.py')
  wait(f,'def twice')
  elisp(f,'(message "ty-cross=%s" (and (equal buffer-file-name "/home/user/helper.py") (= (line-number-at-pos) 1)))')
  wait(f,'ty-cross=t')
  print('PASS cross-file definition uses persisted project source',flush=True)
  elisp(f,'(progn (switch-to-buffer "experiment.py") (delete-other-windows) (message "ty-back"))')
  wait(f,'ty-back')
  source(f,'import numpy as np\n# unicode λ\nx = np.arange(8)\nx.resha')
  key(f,'Tab');wait(f,'x.reshape')
  page.locator('#offline').click();expect(page.locator('#offline')).to_have_text('Offline cached',timeout=30000)
  server.shutdown();server.server_close();page.context.set_offline(True)
  page.reload(wait_until='domcontentloaded');f=wait_for_runtimes(page)
  source(f,'import numpy as np\nnp.linsp')
  key(f,'Tab');wait(f,'np.linspace',timeout=30000)
  print('PASS full ty and NumPy API analysis on offline cold reload',flush=True)
 except Exception:
  print(screen(f),flush=True);print('STATUS',page.locator('#ty-status').get_attribute('title'),flush=True);raise
 finally:b.close()
