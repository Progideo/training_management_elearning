# Injected only in disposable databases with training_elearning_sale installed.



def _d01_sale(self, before_confirmation):
    from odoo.tests import new_test_user
    manager = new_test_user(self.env, login="d01_sales", groups="training_elearning_sale.group_learning_sales_manager")
    product = self.env["product.product"].with_user(manager).create({
        "name": "D01", "type": "service", "list_price": 200, "learning_channel_id": self.edition.id,
    })
    buyer = self.env["res.partner"].create({"name": "D01 fictional buyer"})
    if before_confirmation:
        self.tool.write({"enabled": False})
    order = self.env["sale.order"].with_user(manager).create({
        "partner_id": buyer.id,
        "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 1})],
    })
    if before_confirmation and D01_BASELINE:
        self.assertFalse(self.lab.sudo()._learning_supported())
        with self.assertRaises(ValidationError):
            self.edition.sudo()._learning_check_contents()
        with self.assertRaises(ValidationError):
            order.action_confirm()
        self.assertNotEqual(order.state, "sale")
        return
    order.action_confirm()
    self.assertEqual(order.state, "sale")
    line = order.order_line
    plan = line.learning_plan
    lab = next(i for i in plan["slides"] if i["id"] == self.lab.id)
    self.assertEqual(lab["link"], self.lab.lti_link)
    self.assertFalse(lab["required"])
    line.action_learning_authorize("D01 authorized")
    seat = self.env["training.elearning.sale.allocation"].with_user(manager).create({
        "line_id": line.id, "partner_id": self.other.partner_id.id,
    })
    if not before_confirmation:
        self.tool.write({"enabled": False})
    if D01_BASELINE:
        self.assertFalse(self.lab.sudo()._learning_supported())
        with self.assertRaises(ValidationError):
            seat.action_learning_activate()
        self.assertFalse(seat.activated_at)
        return
    seat.action_learning_activate()
    member = seat.membership_id
    self.assertTrue(seat.activated_at)
    self.assertEqual(member.learning_state, "active")
    self.assertEqual(member.learning_plan, plan)
    self.assertEqual(member.completion, 0)
    service = self.service.with_user(self.other)
    service._declare(member.id, self.first.id)
    args = member.id, self.lab.id, "d01-sale", ISS
    with self.assertRaises(AccessError):
        service._lti_start(*args)
    self.assertEqual(member.completion, 50)
    self.tool.write({"enabled": True})
    self.assertTrue(service._lti_start(*args).startswith(TOOL + "/login?"))
    self.assertEqual(member.completion, 50)
    self.assertEqual(member.learning_plan, plan)
    self.assertEqual(line.learning_plan, plan)


def test_d01_order(self):
    self._d01_sale(True)


def test_d01_seat(self):
    self._d01_sale(False)
