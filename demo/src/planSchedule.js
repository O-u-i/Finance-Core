const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function dueSchedule(plan) {
  if (!plan.recurringMonthly) return plan.startDate;
  const interval = plan.repeatEveryMonths || 1;
  if (interval === 1) return `Day ${plan.dayOfMonth} each month`;
  if (!/^[0-9]{4}-(0[1-9]|1[0-2])-[0-9]{2}$/.test(plan.startDate)) return 'Enter a start date to set the due months.';
  const anchor = Number(plan.startDate.slice(5, 7)) - 1;
  const scheduled = months.filter((_, index) => (index - anchor) % interval === 0);
  return `${scheduled.join(' / ')} · day ${plan.dayOfMonth}`;
}
