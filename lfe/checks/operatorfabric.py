"""Exercise OperatorFabric reminder operations with a fixed clock and an in-memory repository."""
from lfe.worker import check
from .typescript import invoke

PROGRAM = """
['model/card.model', 'model/reminder.model', 'application/reminderUtils',
 'application/reminderService'].forEach(compile);
const {getNextTimeForRepeating} = require('./application/reminderUtils');
const ReminderService = require('./application/reminderService').default;
const start = Date.UTC(2025, 0, 1);
Date.now = () => start + 1;
const interval = params.interval;
const offsets = [3, 1, 0, 2, 4].map(n => n * interval);
const card = {
    id: 'exercise', uid: 'first', secondsBeforeTimeSpanForReminder: 30,
    timeSpans: offsets.map(t => ({start: start + 1000 * t})),
    endDate: start + 3000 * interval
};
const result = [1, interval, 2 * interval - 1, 3 * interval - 1, 3 * interval + 1].map(t => {
    const next = getNextTimeForRepeating(card, start + 1000 * t);
    return next === -1 ? null : (next - start) / 1000;
});
async function run() {
    const rows = new Map();
    const repository = {
        getReminder: id => rows.get(id),
        removeReminder: id => assert.ok(rows.delete(id)),
        persistReminder: row => {
            assert.ok(!rows.has(row.cardId));
            rows.set(row.cardId, row);
        },
        updateReminder: row => {
            assert.equal(row.cardUid, rows.get(row.cardId).cardUid);
            rows.set(row.cardId, row);
        }
    };
    const service = new ReminderService().setDatabaseService(repository)
        .setLogger({debug() {}, info() {}, warn(message) { throw Error(message); }});
    const send = op => service.onMessage({content: JSON.stringify(op)});
    const seconds = () => (rows.get(card.id).timeForReminding - start) / 1000;
    await send({type: 'ADD', card});
    const reminders = [seconds()];
    await send({type: 'UPDATE', card});
    reminders.push(seconds());
    await send({type: 'UPDATE', card: {...card, uid: 'second'}});
    assert.equal(rows.get(card.id).cardUid, 'second');
    reminders.push(seconds());
    await send({type: 'DELETE', cardId: card.id});
    assert.equal(rows.size, 0);
    console.log(JSON.stringify({result, reminders, remaining: rows.size}));
}
run().catch(e => {console.error(e); process.exitCode = 1;});
"""


def run():
    return study(900)


def study(reminder_interval_s):
    t = reminder_interval_s
    output = invoke(PROGRAM, dict(interval=t))
    check(output["result"] == [t, t, 2*t, 3*t, None], "reminder-order-or-expiration")
    check(output["reminders"] == [t-30, 2*t-30, t-30] and output["remaining"] == 0, "reminder-state")
    return dict(next_offset_s=output["result"], expiry_offset_s=3*t,
                reminder_offset_s=output["reminders"], remaining_after_delete=output["remaining"])
