import base64
import json
import secrets
from datetime import timedelta
from uuid import uuid4

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.training_lti import protocol
from .. import labs_core as core


def decode(value):
    return base64.b64decode(value, validate=True).decode('utf8') if value else ''


class Lab(models.Model):
    _name = 'training.lab'
    _description = 'Activité NeoPro Labs'
    _rec_name = 'title'

    slide_id = fields.Many2one('slide.slide', required=True, ondelete='restrict', string='Activité LTI')
    company_id = fields.Many2one(related='slide_id.channel_id.learning_company_id', store=True)
    title = fields.Char(required=True, string='Titre')
    instructions = fields.Text(required=True, string='Consignes')
    fallback = fields.Text(required=True, string='Solution de repli')
    tool = fields.Selection([('bpmn', 'BPMN')], default='bpmn', required=True, string='Outil')
    exercises = fields.One2many('training.lab.exercise', 'lab_id', string='Exercices')
    versions = fields.One2many('training.lab.version', 'lab_id', readonly=True, string='Historique')
    current_id = fields.Many2one('training.lab.version', readonly=True, copy=False, string='Version active')
    destination_id = fields.Many2one('slide.slide', copy=False, string='Copier vers cette activité LTI')
    _unique = models.Constraint('UNIQUE(slide_id)', 'Cette activité est déjà configurée.')

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [dict(v, current_id=False, versions=[]) for v in vals_list]
        labs = super().create(vals_list)
        for lab in labs:
            lab._check_slide()
        return labs

    def _check_slide(self):
        self.ensure_one()
        slide = self.slide_id
        slide.check_access('read')
        slide.channel_id.check_access('write')
        if slide.slide_category != 'learning_lti' or not slide.lti_link or self.company_id not in self.env.companies:
            raise AccessError('Choisissez une activité LTI autorisée.')

    def write(self, vals):
        if set(vals) & {'current_id', 'versions', 'slide_id', 'company_id'}:
            raise AccessError('Affectation protégée.')
        for lab in self:
            lab._check_slide()
        return super().write(vals)

    def _snapshot(self):
        try:
            return core.configuration(dict(tool=self.tool, title=self.title, instructions=self.instructions,
                                           fallback=self.fallback, items=[x._item() for x in self.exercises]))
        except (ValueError, UnicodeError, TypeError):
            raise ValidationError('Vérifiez les consignes, seuils et modèles BPMN (1 Mo par fichier, 4 Mo au total).') from None

    def _activate(self, snapshot):
        self.ensure_one()
        self.check_access('write')
        self._check_slide()
        if not self.env.user.has_group('training_elearning_lti.group_labs_validator'):
            raise AccessError('Visa Labs requis.')
        self.env.cr.execute('SELECT id FROM training_lab WHERE id=%s FOR UPDATE', [self.id])
        version = False
        if snapshot:
            version = self.env['training.lab.version'].sudo().create(dict(
                lab_id=self.id, payload=snapshot, fingerprint=core.digest(snapshot),
                label='v%d' % (len(self.versions) + 1), number=len(self.versions) + 1, actor_id=self.env.uid))
        super(Lab, self).write({'current_id': version.id if version else False})
        # _lti_context immediately checks the active version with a locking SQL read.
        self.flush_recordset(['current_id'])
        # Les sessions précédentes sont invalidées par la nouvelle identité de version.

    def action_preview(self):
        self.ensure_one()
        self.check_access('read')
        self._check_slide()
        data = self._snapshot()
        previous = {x['id']: x for x in self.current_id.payload['items']} if self.current_id else {}
        lines = [data['title'], data['instructions'], data['fallback']]
        for item in data['items']:
            before = previous.pop(item['id'], None)
            status = 'Ajout' if not before else ('Identique' if item == before else 'Modifié')
            lines.append(f"{status} · {item['name']} · {item['brief']} · {item['tasks']} tâches / {item['lanes']} couloirs")
        lines += ['Retrait · ' + x['name'] for x in previous.values()]
        return dict(type='ir.actions.client', tag='display_notification', params=dict(
            title='Contrôle du brouillon', message=chr(10).join(lines), sticky=True, type='info'))

    def action_activate(self):
        self.ensure_one()
        self._activate(self._snapshot())

    def action_disable(self):
        self._activate(None)

    def action_duplicate(self):
        self.ensure_one()
        self.check_access('read')
        self._check_slide()
        target = self.destination_id
        if not target or target.channel_id.learning_company_id != self.company_id:
            raise ValidationError('Choisissez une destination de la même société.')
        lines = []
        for exercise in self.exercises:
            values = exercise.with_context(bin_size=False).copy_data()[0]
            values.pop('lab_id', None)
            values.pop('code', None)
            # Conserver le libellé pédagogique, sans suffixe de copie Odoo.
            values['name'] = exercise.name
            lines.append(Command.create(values))
        new = self.copy({'slide_id': target.id, 'exercises': lines})
        return dict(type='ir.actions.act_window', res_model=self._name, res_id=new.id, view_mode='form', target='current')


class Exercise(models.Model):
    _name = 'training.lab.exercise'
    _description = 'Exercice BPMN'
    _order = 'sequence,id'

    lab_id = fields.Many2one('training.lab', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='lab_id.company_id', store=True)
    code = fields.Char(readonly=True, copy=False, required=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True, string='Exercice')
    brief = fields.Text(required=True, string='Consigne')
    starter = fields.Binary(attachment=False, string='Départ BPMN (sinon vierge)')
    alternative = fields.Binary(attachment=False, string='Modèle alternatif BPMN')
    resource = fields.Binary(attachment=False, string='Document de départ TXT UTF-8')
    tasks = fields.Integer(default=3, string='Tâches minimum')
    lanes = fields.Integer(default=2, string='Couloirs minimum')
    gateway = fields.Boolean(default=True, string='Décision attendue')
    svg = fields.Boolean(default=True, string='Autoriser export SVG')

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create([dict(v, code=uuid4().hex) for v in vals_list])
        for lab in records.mapped('lab_id'):
            lab._check_slide()
        return records

    def write(self, vals):
        if 'lab_id' in vals and self and all(line.lab_id.id == vals['lab_id'] for line in self):
            vals = {k: v for k, v in vals.items() if k != 'lab_id'}
        if set(vals) & {'code', 'lab_id', 'company_id'}:
            raise AccessError('Identité protégée.')
        for lab in self.mapped('lab_id'):
            lab._check_slide()
        return super().write(vals)

    def unlink(self):
        for lab in self.mapped('lab_id'):
            lab._check_slide()
        return super().unlink()

    def _item(self):
        x = self.with_context(bin_size=False)
        resource = decode(x.resource)
        core.require(len(resource.encode()) <= 250000 and chr(0) not in resource)
        return dict(id=x.code, name=x.name, brief=x.brief, start=decode(x.starter) or core.BLANK,
                    alternative=decode(x.alternative), resource=resource, tasks=x.tasks,
                    lanes=x.lanes, gateway=x.gateway, svg=x.svg)


class Version(models.Model):
    _name = 'training.lab.version'
    _description = 'Version Labs figée'
    _order = 'id desc'
    _rec_name = 'label'
    label = fields.Char(string='Version active')
    lab_id = fields.Many2one('training.lab', required=True, ondelete='restrict')
    company_id = fields.Many2one(related='lab_id.company_id', store=True)
    number = fields.Integer(string='Version')
    payload = fields.Json()
    actor_id = fields.Many2one('res.users', string='Validateur')
    fingerprint = fields.Char(string='Empreinte')
    _unique = models.Constraint('UNIQUE(lab_id,number)', 'Version concurrente.')

    def action_restore(self):
        self.ensure_one()
        self.check_access('read')
        self.lab_id._activate(core.configuration(self.payload))


class Work(models.Model):
    _name = 'training.lab.work'
    _description = 'Brouillon privé Labs'
    scope = fields.Char(required=True)
    state = fields.Json(required=True)
    history = fields.Json()
    _unique = models.Constraint('UNIQUE(scope)', 'Écriture concurrente.')


class Session(models.Model):
    _name = 'training.lab.session'
    _description = 'Autorisation temporaire Labs'
    ticket = fields.Char(required=True)
    expires = fields.Datetime(required=True)
    opened = fields.Boolean()
    lab_id = fields.Many2one('training.lab', required=True)
    version_id = fields.Many2one('training.lab.version', required=True)
    user_id = fields.Many2one('res.users', required=True)
    member = fields.Integer(required=True)
    binding = fields.Char(required=True)
    origin = fields.Char(required=True)
    owner = fields.Char(required=True)
    _unique = models.Constraint('UNIQUE(ticket)', 'Session déjà émise.')

    @api.autovacuum
    def _purge(self):
        self.sudo().search([('expires', '<=', fields.Datetime.now())], limit=5000).unlink()

    @api.model
    def _operate(self, data):
        op = data['op']
        opening = op == 'open'
        key = (core.digest('open', data['nonce'], data['link'], data['subject'], data['deployment'], data['client'])
               if opening else core.digest('session', data['session']))
        self.env.cr.execute("""SELECT id FROM training_lab_session WHERE ticket=%s
            AND expires > (clock_timestamp() AT TIME ZONE 'UTC') FOR UPDATE""", [key])
        row = self.env.cr.fetchone()
        core.require(row)
        s = self.sudo().browse(row[0])
        lab = s.lab_id
        core.require(s.opened != opening and s.user_id.active and lab.current_id == s.version_id)
        service = self.env['training.lti.launch'].with_user(s.user_id).with_context(
            {}, allowed_company_ids=[lab.company_id.id])
        dep, args, role = service._launch_context('el', s.member, lab.slide_id.id, key, s.origin)
        core.require(role == protocol.LEARNER and core.digest(*args[3:]) == s.binding)
        version = s.version_id
        if opening:
            token = secrets.token_urlsafe(32)
            s.write(dict(ticket=core.digest('session', token), opened=True,
                         expires=fields.Datetime.now() + timedelta(hours=2)))
            # Make the one-use ticket replacement visible to subsequent SQL lookups.
            s.flush_recordset(['ticket', 'opened', 'expires'])
            return dict(session=token, config=dict(version.payload, version=version.number))
        code = data['exercise']
        core.require(any(x['id'] == code for x in version.payload['items']))
        scope = core.digest(s.owner, code)
        store = self.env['training.lab.work'].sudo()
        self.env.cr.execute('SELECT id FROM training_lab_work WHERE scope=%s FOR UPDATE', [scope])
        found = self.env.cr.fetchone()
        work = store.browse(found[0]) if found else None
        old = work.state if work else dict(revision=0, xml=None, version=version.number)
        state = core.transition(old, op, data, version.number)
        if op != 'read':
            if work:
                work.write(dict(state=state, history=([old] + (work.history or []))[:2]))
            else:
                self.env.cr.execute("""INSERT INTO training_lab_work(scope,state,write_date,create_date)
                    VALUES (%s,%s::jsonb,now(),now()) ON CONFLICT(scope) DO NOTHING RETURNING id""",
                    [scope, json.dumps(state)])
                if not self.env.cr.fetchone():
                    raise FileExistsError()
        return state
