# SPDX-License-Identifier: GPL-3.0-or-later
def register():
    from . import actions
    actions.register()

def unregister():
    from . import actions
    actions.unregister()
