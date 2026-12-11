let state={habits:[],archived_habits:[],checks:[],tasks:[],transactions:[],month:"",habit_analytics:null};
let financeData={summary:null,budget:null,wallets:[],goals:[],transactions:[],recurring:[],notifications:[],calendar:[]};
let editingTransactionId=null,editingGoalId=null,editingWalletId=null,editingRecurringId=null,selectedSavingsGoalId=null,selectedDetailTransaction=null,activeFinancePanel="overview";
let editingHabitId=null,selectedHistoryHabitId=null,selectedMilestoneHabitId=null,showArchivedHabits=false,habitReminderTimer=null;
let transactionFilterMonth="";
const sentHabitReminders=new Set();
let editingTaskId=null,taskView="list",taskCalendarMonth=localDate().slice(0,7),showArchivedTasks=false,taskReminderTimer=null,savingTask=false;
const sentTaskNotices=new Set();
const $=id=>document.getElementById(id);
const currencyCode=document.querySelector('meta[name="currency-code"]')?.content||"PHP";
const monthNames=["January","February","March","April","May","June","July","August","September","October","November","December"];
const expenseCategories=["Food and Groceries","Transportation","Bills and Utilities","Rent","Shopping","Entertainment","Healthcare","Education","Subscriptions","Personal Care","Other Expenses"];
const incomeCategories=["Salary","Allowance","Freelance","Business","Investments","Gifts","Other Income"];
const paymentMethods=["Cash","GCash","Maya","Bank Transfer","Debit Card","Credit Card","Other"];
const habitWeekdays=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"];
function monthDays(m){let [y,mo]=m.split("-").map(Number);return new Date(y,mo,0).getDate()}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function api(url,method="GET",body){
  const headers={"Content-Type":"application/json"},csrf=document.querySelector('meta[name="csrf-token"]')?.content;
  if(csrf)headers["X-CSRF-Token"]=csrf;
  const response=await fetch(url,{method,headers,body:body?JSON.stringify(body):undefined});
  const data=await response.json();
  if(!response.ok)throw Error(data.error||"Something went wrong");
  return data;
}
function toast(s){let t=$("toast");t.textContent=s;t.classList.add("show");setTimeout(()=>t.classList.remove("show"),2200)}
function localDate(d=new Date()){return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`}
function formatMoney(cents){return new Intl.NumberFormat("en-PH",{style:"currency",currency:currencyCode}).format(Number(cents||0)/100)}
function formatMoneyAmount(amount){return formatMoney(Math.round(Number(amount||0)*100))}
function formatDate(value){if(!value)return "—";let [y,m,d]=value.slice(0,10).split("-").map(Number);return new Intl.DateTimeFormat("en-PH",{month:"short",day:"numeric",year:"numeric"}).format(new Date(y,m-1,d))}
async function loadData(){
  const month=$("monthPicker").value||localDate().slice(0,7);
  $("habitLoading").classList.remove("hidden");
  try{
    state=await api("/api/data?month="+month);
    state.month=month;
    renderHabits();
    renderTasks();
    $("monthTitle").innerHTML=monthNames[+month.slice(5)-1]+' <span>· Habit Tracker</span>';
    if(!$("budgetView").classList.contains("hidden"))await loadFinanceData();
  }finally{$("habitLoading").classList.add("hidden")}
}
function isDone(hid,day){return state.checks.some(c=>c.habit_id===hid&&c.day===day&&c.done===1)}
function renderHabits(){
  const habits=state.habits,analytics=state.habit_analytics||{},monthDaysCount=monthDays(state.month);
  $("habitCount").textContent=analytics.active_habits??habits.length;
  $("doneCount").textContent=analytics.completed_today||0;
  $("remainingToday").textContent=analytics.remaining_today||0;
  $("progressPct").textContent=`${analytics.today_rate||0}%`;
  $("bestDay").textContent=analytics.best_day?formatDate(analytics.best_day.date):"—";
  $("progressBar").style.width=`${analytics.today_rate||0}%`;
  $("dailyProgressText").textContent=analytics.today_scheduled
    ?`${analytics.completed_today} of ${analytics.today_scheduled} planned today`
    :"No fixed sessions scheduled today";
  $("weeklyRate").textContent=`${analytics.weekly_rate||0}%`;
  $("weeklyRateBadge").textContent=`${analytics.weekly_rate||0}%`;
  $("monthlyRate").textContent=`${analytics.monthly_rate||0}%`;
  $("overallRate").textContent=`${analytics.overall_rate||0}%`;
  $("currentStreakTotal").textContent=analytics.current_streak_total||0;
  $("longestStreak").textContent=analytics.longest_streak||0;
  $("longestStreakHabit").textContent=analytics.longest_streak_habit||"No streaks yet";
  $("bestHabit").textContent=analytics.best_performing_habit||"—";
  $("consistentHabit").textContent=analytics.most_consistent_habit||"—";
  $("monthlyScheduled").textContent=analytics.monthly_scheduled||0;
  $("monthlyCompleted").textContent=analytics.monthly_completed||0;
  $("monthlyMissed").textContent=analytics.monthly_missed||0;
  $("monthlyBestHabit").textContent=analytics.best_month_habit||"—";
  $("weeklySummaryText").textContent=`${analytics.weekly_completed||0} of ${analytics.weekly_scheduled||0} scheduled sessions completed this week`;
  $("weeklyProgressBar").style.width=`${analytics.weekly_rate||0}%`;
  $("monthlySummaryText").textContent=`${analytics.monthly_completed||0} completed · ${analytics.monthly_missed||0} missed · ${analytics.monthly_pending||0} still open`;

  let head='<tr><th>Habit / schedule</th>';
  for(let day=1;day<=monthDaysCount;day++){
    const weekday=(new Date(Number(state.month.slice(0,4)),Number(state.month.slice(5))-1,day).getDay()+6)%7;
    head+=`<th class="${weekday>=5?'weekend':''}"><div>${habitWeekdays[weekday].slice(0,3)}</div><small>${day}</small></th>`;
  }
  head+='<th>DONE</th></tr>';
  $("habitHead").innerHTML=head;
  $("habitBody").innerHTML=habits.map(habit=>{
    const scheduled=habit.scheduled_days;
    let cells="";
    for(let day=1;day<=monthDaysCount;day++){
      const done=isDone(habit.id,day),isScheduled=scheduled===null?false:scheduled.includes(day);
      const canCheck=habit.flexible_schedule||isScheduled||done;
      const title=done?"Completed":isScheduled?"Mark scheduled session complete":habit.flexible_schedule?"Record a flexible session":"Not scheduled";
      cells+=`<td class="${isScheduled?'scheduled-cell':habit.flexible_schedule?'flexible-cell':''}"><button type="button" class="day-btn ${done?'done':''} ${!canCheck?'unscheduled':''}" title="${title}" aria-label="${escapeHtml(habit.name)} ${habitWeekdays[(new Date(Number(state.month.slice(0,4)),Number(state.month.slice(5))-1,day).getDay()+6)%7]} ${day}: ${title}" ${canCheck?'':"disabled"} onclick="toggleCheck(${habit.id},${day},${!done})">${done?'✓':habit.flexible_schedule?'·':''}</button></td>`;
    }
    const totals=habit.month_stats||{completed:0,scheduled:0};
    return `<tr><td><div class="habit-table-label"><span style="--habit-color:${habit.color}">${escapeHtml(habit.icon)}</span><div><strong>${escapeHtml(habit.name)}</strong><small>${escapeHtml(scheduleLabel(habit))}</small></div></div></td>${cells}<td class="habit-total">${totals.completed}/${totals.scheduled}</td></tr>`;
  }).join("")||`<tr><td colspan="${monthDaysCount+2}" class="habit-empty-cell">No active habits. Add a habit or restore one from your archive.</td></tr>`;
  renderHabitCards();
  renderArchivedHabits();
  renderWeeklySummary();
  renderHabitAnalytics();
  renderHabitReminders();
}

function scheduleLabel(habit){
  if(habit.schedule_type==="daily")return"Every day";
  if(habit.schedule_type==="weekly"&&habit.schedule_days.length)return habit.schedule_days.map(day=>habitWeekdays[day].slice(0,3)).join(", ");
  if(habit.schedule_type==="monthly"&&habit.schedule_days.length)return`Custom · day ${habit.schedule_days.join(", ")}`;
  return`Flexible · ${habit.schedule_frequency} per ${habit.schedule_type==="weekly"?"week":"month"}`;
}

function renderHabitCards(){
  const query=$("habitSearch").value.trim().toLocaleLowerCase();
  const category=$("habitCategoryFilter").value;
  const sort=$("habitSort").value;
  let habits=state.habits.filter(habit=>{
    if(category!=="All"&&habit.category!==category)return false;
    return !query||`${habit.name} ${habit.description} ${habit.category}`.toLocaleLowerCase().includes(query);
  });
  if(sort==="name")habits.sort((a,b)=>a.name.localeCompare(b.name,undefined,{sensitivity:"base"}));
  if(sort==="streak")habits.sort((a,b)=>b.metrics.current_streak-a.metrics.current_streak||a.name.localeCompare(b.name));
  if(sort==="rate")habits.sort((a,b)=>b.metrics.completion_rate-a.metrics.completion_rate||a.name.localeCompare(b.name));
  $("habitManagementList").innerHTML=habits.length?habits.map(habit=>{
    const index=state.habits.indexOf(habit);
    const metrics=habit.metrics,month=habit.month_stats;
    const milestones=habit.milestones.map(item=>`<div class="habit-milestone ${item.is_achieved?'achieved':''}"><div><span>${escapeHtml(milestoneLabel(item))}</span><b>${item.current}/${item.target}</b><button type="button" class="mini-action" aria-label="Remove milestone" onclick="deleteMilestone(${habit.id},${item.id})">×</button></div><div class="milestone-track"><span style="width:${item.progress}%"></span></div></div>`).join("");
    const relatedRecord=habit.related_tracker?(state.habit_related_records?.[habit.related_tracker]||[]).find(item=>item.id===habit.related_id):null;
    const related=habit.related_tracker?`<div class="habit-next-line">Related: ${habit.related_tracker==="task"?"Task":"Savings goal"} · ${escapeHtml(relatedRecord?.name||`#${habit.related_id}`)}</div>`:"";
    const canReorder=sort==="order"&&category==="All"&&!query;
    return `<article class="card habit-loadout" style="--habit-color:${habit.color}"><div class="loadout-heading"><span class="loadout-icon">${escapeHtml(habit.icon)}</span><div class="loadout-title"><h3>${escapeHtml(habit.name)}</h3><span>${escapeHtml(habit.category)} · ${escapeHtml(scheduleLabel(habit))}</span></div>${canReorder?`<div class="loadout-order"><button type="button" class="mini-action" aria-label="Move ${escapeHtml(habit.name)} up" ${index===0?'disabled':''} onclick="reorderHabit(${index},-1)">↑</button><button type="button" class="mini-action" aria-label="Move ${escapeHtml(habit.name)} down" ${index===state.habits.length-1?'disabled':''} onclick="reorderHabit(${index},1)">↓</button></div>`:""}</div>${habit.description?`<p class="loadout-description">${escapeHtml(habit.description)}</p>`:''}<div class="loadout-metrics"><span><b>${metrics.current_streak}</b> current ${escapeHtml(metrics.streak_unit)} streak</span><span><b>${metrics.longest_streak}</b> longest</span><span><b>${metrics.completion_rate}%</b> lifetime rate</span><span><b>${month.completed}/${month.scheduled}</b> this month</span></div><div class="habit-next-line">Last done: ${metrics.last_completed_date?formatDate(metrics.last_completed_date):"Never"} <span>·</span> Next: ${escapeHtml(metrics.next_scheduled_day==="Flexible"?"Flexible session":metrics.next_scheduled_day.includes("·")?metrics.next_scheduled_day:formatDate(metrics.next_scheduled_day))}</div>${related}${milestones?`<div class="habit-milestones">${milestones}</div>`:''}<div class="habit-card-actions"><button type="button" class="secondary-btn compact-btn" onclick="openHabitForm(${habit.id})">Edit</button><button type="button" class="secondary-btn compact-btn" onclick="viewHabitHistory(${habit.id})">History</button><button type="button" class="secondary-btn compact-btn" onclick="openMilestoneForm(${habit.id})">+ Milestone</button><button type="button" class="delete-btn" aria-label="Archive ${escapeHtml(habit.name)}" onclick="archiveHabit(${habit.id})">Archive</button></div></article>`;
  }).join(""):'<div class="empty-card"><span class="empty-orbit">✦</span><h3>No matching habits</h3><p>Try a different search or category, or create a new habit.</p><button class="primary-btn" type="button" onclick="openHabitForm()">Create a habit</button></div>';
}

function milestoneLabel(item){
  if(item.milestone_type==="completions")return`${item.target} total check-ins`;
  if(item.milestone_type==="streak")return`${item.target} ${item.unit} streak`;
  return`${item.target}% monthly completion`;
}

function renderArchivedHabits(){
  const archived=state.archived_habits||[];
  $("archivedHabitToggle").textContent=`Archived habits (${archived.length})`;
  $("archivedHabitList").classList.toggle("hidden",!showArchivedHabits);
  $("archivedHabitList").innerHTML=archived.length?archived.map(habit=>`<article class="archived-habit-row"><span class="loadout-icon">${escapeHtml(habit.icon)}</span><div><strong>${escapeHtml(habit.name)}</strong><small>${escapeHtml(habit.category)} · ${habit.history_record_count} historical check-ins</small></div><button type="button" class="secondary-btn compact-btn" onclick="viewHabitHistory(${habit.id})">History</button><button type="button" class="primary-btn compact-btn" onclick="restoreHabit(${habit.id})">Restore</button>${habit.history_record_count===0&&habit.milestones.length===0?`<button type="button" class="delete-btn" onclick="permanentlyDeleteHabit(${habit.id})">Delete</button>`:""}</article>`).join(""):'<p class="budget-empty">No archived habits. Archived habits keep their complete check-in history.</p>';
}

function renderWeeklySummary(){
  const analytics=state.habit_analytics||{};
  const data=analytics.weekly_trend||[];
  $("weeklyHabitChart").innerHTML=data.map(item=>`<div class="weekly-bar-item" title="${item.completed}/${item.scheduled} sessions · ${item.rate}%"><span>${escapeHtml(item.label)}</span><div><i style="height:${item.rate}%"></i></div><b>${item.rate}%</b></div>`).join("")||'<p class="budget-empty">Weekly trends will appear as scheduled sessions are tracked.</p>';
}

function renderHabitAnalytics(){
  const analytics=state.habit_analytics||{};
  drawChart(analytics.trend||[]);
  drawMonthlyHabitTrend(analytics.monthly_trend||[]);
  $("yearlyHabitTitle").textContent=`${state.month.slice(0,4)} at a glance`;
  drawYearlyHabitTrend(analytics.yearly_trend||[]);
  $("categoryHabitRates").innerHTML=(analytics.category_rates||[]).map(item=>`<div class="category-rate-row"><span>${escapeHtml(item.category)}</span><div class="category-rate-track"><i style="width:${item.rate}%"></i></div><b>${item.rate}%</b><small>${item.completed}/${item.scheduled}</small></div>`).join("")||'<p class="budget-empty">Category analytics will appear once schedules are completed.</p>';
  $("habitHeatmap").innerHTML=(analytics.heatmap||[]).map(item=>{
    const intensity=item.scheduled?Math.min(4,Math.ceil(item.completed*4/item.scheduled)):Math.min(4,item.completed);
    return `<span class="heat-cell heat-${intensity}" title="${formatDate(item.date)} · ${item.completed}/${item.scheduled} scheduled" aria-label="${formatDate(item.date)}: ${item.completed} of ${item.scheduled} completed"></span>`;
  }).join("");
  $("habitComparison").innerHTML=(analytics.habit_comparison||[]).map(item=>`<div class="comparison-row"><span class="comparison-icon">${escapeHtml(item.icon)}</span><strong>${escapeHtml(item.name)}</strong><div class="comparison-track"><i style="width:${item.rate}%"></i></div><b>${item.rate}%</b><small>${item.current_streak}/${item.longest_streak} ${escapeHtml(item.streak_unit)}</small></div>`).join("")||'<p class="budget-empty">Habit comparisons will appear here.</p>';
}

function drawMonthlyHabitTrend(months){
  const canvas=$("monthlyHabitChart"),ctx=canvas.getContext("2d"),width=canvas.clientWidth,height=180,ratio=window.devicePixelRatio||1;
  canvas.style.height=`${height}px`;canvas.width=width*ratio;canvas.height=height*ratio;ctx.scale(ratio,ratio);ctx.clearRect(0,0,width,height);
  const pad={left:32,right:12,top:14,bottom:29},plotWidth=width-pad.left-pad.right,plotHeight=height-pad.top-pad.bottom;
  ctx.font="9px Segoe UI, Arial";ctx.strokeStyle="rgba(132,152,195,.14)";ctx.fillStyle="#8290a8";
  for(let tick=0;tick<=4;tick++){const y=pad.top+plotHeight*tick/4;ctx.beginPath();ctx.moveTo(pad.left,y);ctx.lineTo(width-pad.right,y);ctx.stroke();ctx.fillText(`${100-tick*25}%`,2,y+3)}
  const group=plotWidth/Math.max(months.length,1),barWidth=Math.min(24,group*.5);
  months.forEach((item,index)=>{
    const x=pad.left+group*index+(group-barWidth)/2,barHeight=item.rate/100*plotHeight;
    const gradient=ctx.createLinearGradient(0,pad.top+plotHeight-barHeight,0,pad.top+plotHeight);gradient.addColorStop(0,"#35f0d0");gradient.addColorStop(1,"#3589ff");
    ctx.fillStyle=gradient;ctx.fillRect(x,pad.top+plotHeight-barHeight,barWidth,barHeight);
    ctx.fillStyle="#c1ccdf";ctx.textAlign="center";ctx.fillText(item.label,x+barWidth/2,height-10);
    if(item.scheduled)ctx.fillText(`${item.rate}%`,x+barWidth/2,Math.max(10,pad.top+plotHeight-barHeight-4));
  });
  ctx.textAlign="left";
}

function drawYearlyHabitTrend(months){
  const canvas=$("yearlyHabitChart"),ctx=canvas.getContext("2d"),width=canvas.clientWidth,height=150,ratio=window.devicePixelRatio||1;
  canvas.style.height=`${height}px`;canvas.width=width*ratio;canvas.height=height*ratio;ctx.scale(ratio,ratio);ctx.clearRect(0,0,width,height);
  const pad={left:28,right:8,top:12,bottom:22},plotWidth=width-pad.left-pad.right,plotHeight=height-pad.top-pad.bottom;
  ctx.font="8px Segoe UI, Arial";ctx.strokeStyle="rgba(132,152,195,.14)";ctx.fillStyle="#8290a8";
  for(let tick=0;tick<=4;tick++){const y=pad.top+plotHeight*tick/4;ctx.beginPath();ctx.moveTo(pad.left,y);ctx.lineTo(width-pad.right,y);ctx.stroke();ctx.fillText(`${100-tick*25}%`,0,y+3)}
  const group=plotWidth/Math.max(months.length,1),barWidth=Math.max(2,Math.min(16,group*.55));
  months.forEach((item,index)=>{
    const x=pad.left+group*index+(group-barWidth)/2,barHeight=item.rate/100*plotHeight;
    ctx.fillStyle=item.scheduled?"#35f0d0":"rgba(132,152,195,.08)";
    ctx.fillRect(x,pad.top+plotHeight-barHeight,barWidth,Math.max(barHeight,1));
    ctx.fillStyle="#c1ccdf";ctx.textAlign="center";ctx.fillText(item.label,x+barWidth/2,height-6);
  });
  ctx.textAlign="left";
}

async function toggleCheck(habitId,day,done){
  try{
    const result=await api("/api/check","POST",{habit_id:habitId,day,month:state.month,done});
    await loadData();
    if(result.milestones_achieved?.length)toast(`Milestone achieved: ${result.milestones_achieved.length} new reward${result.milestones_achieved.length===1?"":"s"}!`);
    else toast(done?"Check-in saved.":"Check-in removed.");
  }catch(error){toast(error.message)}
}

function openHabitForm(habitId=null){
  const habit=habitId?state.habits.find(item=>item.id===habitId):null;
  editingHabitId=habit?.id||null;
  $("habitModalTitle").textContent=habit?"Edit habit":"Create a habit";
  $("habitName").value=habit?.name||"";
  $("habitDescription").value=habit?.description||"";
  $("habitCategory").value=habit?.category||"Personal";
  $("habitIcon").value=habit?.icon||"✦";
  $("habitColor").value=habit?.color||"#35f0d0";
  $("habitScheduleType").value=habit?.schedule_type||"daily";
  $("habitScheduleFrequency").value=habit?.schedule_frequency||1;
  $("habitMonthlyDays").value=habit?.schedule_type==="monthly"&&habit.schedule_days.length?habit.schedule_days.join(", "):"";
  document.querySelectorAll(".habit-weekday").forEach(input=>input.checked=habit?.schedule_type==="weekly"&&habit.schedule_days.includes(Number(input.value)));
  document.querySelectorAll(".habit-reminder-day").forEach(input=>input.checked=habit?.reminder_days.includes(Number(input.value)));
  $("habitReminderEnabled").checked=!!habit?.reminder_enabled;
  $("habitReminderTime").value=habit?.reminder_time||"09:00";
  $("habitReminderMessage").value=habit?.reminder_message||"";
  $("habitRelatedTracker").value=habit?.related_tracker||"";
  updateHabitRelationshipControls(habit?.related_id||"");
  updateScheduleControls();
  $("habitModal").classList.remove("hidden");
  $("habitName").focus();
}

function updateHabitRelationshipControls(selectedId=""){
  const tracker=$("habitRelatedTracker").value;
  const hasTracker=Boolean(tracker);
  const records=state.habit_related_records?.[tracker]||[];
  $("habitRelatedId").innerHTML=hasTracker
    ?'<option value="">Choose a record</option>'+records.map(item=>`<option value="${item.id}">${escapeHtml(item.name)}</option>`).join("")
    :'<option value="">Choose a tracker first</option>';
  $("habitRelatedId").disabled=!hasTracker;
  $("habitRelatedId").required=hasTracker;
  $("habitRelatedId").value=selectedId?String(selectedId):"";
}

function closeHabitForm(){$("habitModal").classList.add("hidden")}

function updateScheduleControls(){
  const type=$("habitScheduleType").value;
  $("weeklyScheduleControls").classList.toggle("hidden",type!=="weekly");
  $("monthlyScheduleControls").classList.toggle("hidden",type!=="monthly");
  const hasWeekdays=Array.from(document.querySelectorAll(".habit-weekday")).some(input=>input.checked);
  const hasMonthdays=$("habitMonthlyDays").value.trim().length>0;
  const frequencyRequired=type!=="daily"&&!(type==="weekly"&&hasWeekdays)&&!(type==="monthly"&&hasMonthdays);
  $("habitFrequencyControl").classList.toggle("hidden",!frequencyRequired);
  $("habitScheduleFrequency").required=frequencyRequired;
  $("habitScheduleFrequency").max=type==="weekly"?"7":"31";
  $("habitFrequencyHelp").textContent=type==="weekly"?"Required sessions in each week.":"Required sessions in each month.";
}

async function saveHabit(event){
  event.preventDefault();
  const type=$("habitScheduleType").value;
  let scheduleDays=[];
  if(type==="weekly")scheduleDays=Array.from(document.querySelectorAll(".habit-weekday:checked")).map(input=>Number(input.value));
  if(type==="monthly"){
    const raw=$("habitMonthlyDays").value.trim();
    if(raw){
      scheduleDays=raw.split(",").map(value=>Number(value.trim()));
      if(scheduleDays.some(value=>!Number.isInteger(value)||value<1||value>31)){
        toast("Enter selected month days as numbers from 1 to 31.");return;
      }
      scheduleDays=[...new Set(scheduleDays)].sort((a,b)=>a-b);
    }
  }
  const reminderDays=Array.from(document.querySelectorAll(".habit-reminder-day:checked")).map(input=>Number(input.value));
  const payload={
    name:$("habitName").value,description:$("habitDescription").value,
    category:$("habitCategory").value,icon:$("habitIcon").value||"✦",
    color:$("habitColor").value,schedule_type:type,schedule_days:scheduleDays,
    schedule_frequency:scheduleDays.length?scheduleDays.length:Number($("habitScheduleFrequency").value),
    reminder_enabled:$("habitReminderEnabled").checked,
    reminder_time:$("habitReminderTime").value,reminder_days:reminderDays,
    reminder_message:$("habitReminderMessage").value,
    related_tracker:$("habitRelatedTracker").value,
    related_id:$("habitRelatedTracker").value&&$("habitRelatedId").value
      ?Number($("habitRelatedId").value):null
  };
  try{
    if(editingHabitId)await api(`/api/habits/${editingHabitId}`,"PATCH",payload);
    else await api("/api/habits","POST",payload);
    closeHabitForm();
    await loadData();
    toast(editingHabitId?"Habit updated.":"Habit created.");
    editingHabitId=null;
  }catch(error){toast(error.message)}
}

async function archiveHabit(habitId){
  const habit=state.habits.find(item=>item.id===habitId);
  if(!habit||!confirm(`Archive “${habit.name}”? Your check-in history will be preserved.`))return;
  try{await api(`/api/habits/${habitId}/archive`,"POST",{});await loadData();toast("Habit archived. History is still available.")}catch(error){toast(error.message)}
}

async function restoreHabit(habitId){
  try{await api(`/api/habits/${habitId}/restore`,"POST",{});await loadData();showArchivedHabits=true;renderArchivedHabits();toast("Habit restored.")}catch(error){toast(error.message)}
}

async function permanentlyDeleteHabit(habitId){
  const habit=state.archived_habits.find(item=>item.id===habitId);
  if(!habit||habit.history_record_count||habit.milestones.length)return;
  if(!confirm(`Permanently delete “${habit.name}”? This cannot be undone.`))return;
  try{
    await api(`/api/habits/${habitId}/permanent`,"DELETE");
    await loadData();
    toast("Habit deleted.");
  }catch(error){toast(error.message)}
}

async function reorderHabit(index,offset){
  const ids=state.habits.map(item=>item.id),target=index+offset;
  if(target<0||target>=ids.length)return;
  [ids[index],ids[target]]=[ids[target],ids[index]];
  try{await api("/api/habits/reorder","POST",{habit_ids:ids});await loadData()}catch(error){toast(error.message)}
}

function drawChart(trend){
  const canvas=$("habitChart"),ctx=canvas.getContext("2d"),width=canvas.clientWidth,height=canvas.clientHeight,ratio=window.devicePixelRatio||1;
  canvas.width=width*ratio;canvas.height=height*ratio;ctx.scale(ratio,ratio);ctx.clearRect(0,0,width,height);
  const pad={left:34,right:12,top:15,bottom:26},plotWidth=width-pad.left-pad.right,plotHeight=height-pad.top-pad.bottom;
  ctx.font="10px Segoe UI, Arial";ctx.strokeStyle="rgba(132,152,195,.15)";ctx.fillStyle="#8491a8";
  for(let line=0;line<=4;line++){const y=pad.top+plotHeight*line/4;ctx.beginPath();ctx.moveTo(pad.left,y);ctx.lineTo(width-pad.right,y);ctx.stroke();ctx.fillText(`${100-line*25}%`,2,y+3)}
  const points=trend.map((item,index)=>({x:pad.left+(trend.length<=1?0:index/(trend.length-1))*plotWidth,y:pad.top+plotHeight-(item.rate/100)*plotHeight,date:item.date}));
  if(points.length){
    ctx.beginPath();points.forEach((point,index)=>index?ctx.lineTo(point.x,point.y):ctx.moveTo(point.x,point.y));ctx.lineTo(points[points.length-1].x,pad.top+plotHeight);ctx.lineTo(points[0].x,pad.top+plotHeight);ctx.closePath();
    const gradient=ctx.createLinearGradient(0,pad.top,0,height);gradient.addColorStop(0,"rgba(53,240,208,.26)");gradient.addColorStop(1,"rgba(53,240,208,0)");ctx.fillStyle=gradient;ctx.fill();
    ctx.beginPath();points.forEach((point,index)=>index?ctx.lineTo(point.x,point.y):ctx.moveTo(point.x,point.y));ctx.strokeStyle="#35f0d0";ctx.lineWidth=2;ctx.stroke();
  }
  const days=trend.length,step=Math.max(1,Math.ceil(days/10));
  for(let index=0;index<days;index+=step){const x=pad.left+(days<=1?0:index/(days-1))*plotWidth;ctx.fillStyle="#8491a8";ctx.fillText(Number(trend[index].date.slice(-2)),x-3,height-6)}
}

async function viewHabitHistory(habitId){
  try{
    const history=await api(`/api/habits/${habitId}/history?month=${state.month}`);
    selectedHistoryHabitId=habitId;
    const habit=history.habit,stats=habit.month_stats;
    $("habitHistoryTitle").textContent=`${habit.icon} ${habit.name} · History`;
    $("habitHistorySummary").innerHTML=`<div class="history-stat"><span>Current streak</span><strong>${habit.metrics.current_streak} ${escapeHtml(habit.metrics.streak_unit)}</strong></div><div class="history-stat"><span>Longest streak</span><strong>${habit.metrics.longest_streak} ${escapeHtml(habit.metrics.streak_unit)}</strong></div><div class="history-stat"><span>Selected month</span><strong>${stats.completed}/${stats.scheduled} · ${stats.rate}%</strong></div><div class="history-stat"><span>Total check-ins</span><strong>${habit.metrics.completed_total}</strong></div>`;
    const firstDay=new Date(`${state.month}-01T12:00:00`),offset=(firstDay.getDay()+6)%7;
    const blankDays=Array.from({length:offset},()=>'<span class="history-day history-day-empty" aria-hidden="true"></span>').join("");
    $("habitHistoryCalendar").innerHTML=blankDays+history.month_calendar.map(item=>`<div class="history-day status-${item.status}" title="${formatDate(item.date)} · ${item.status}"><span>${Number(item.date.slice(-2))}</span><small>${item.status==="completed"?"✓":item.status==="missed"?"×":item.status==="pending"?"•":item.status==="upcoming"?"·":""}</small></div>`).join("");
    $("habitHistoryMonths").innerHTML=history.monthly_history.slice().reverse().map(item=>`<div class="history-month-row"><strong>${monthNames[Number(item.month.slice(5))-1]} ${item.month.slice(0,4)}</strong><span>${item.completed}/${item.scheduled} completed</span><b>${item.rate}%</b><small>${item.missed} missed</small></div>`).join("")||'<p class="budget-empty">No historical months yet.</p>';
    $("habitHistoryRecords").innerHTML=history.checkins.length?history.checkins.slice().reverse().map(item=>`<div class="history-record"><span class="history-record-mark ${item.done?'done':''}">${item.done?"✓":"·"}</span><span>${formatDate(item.date)}</span><small>${item.flexible?"Flexible session":item.scheduled?"Scheduled session":"Recorded on a previously unscheduled day"}</small></div>`).join(""):'<p class="budget-empty">There are no recorded check-ins yet. Missed sessions are shown in the monthly calendar.</p>';
    $("habitHistoryModal").classList.remove("hidden");
  }catch(error){toast(error.message)}
}

function closeHabitHistory(){$("habitHistoryModal").classList.add("hidden")}

function openMilestoneForm(habitId){
  const habit=state.habits.find(item=>item.id===habitId);
  if(!habit)return;
  selectedMilestoneHabitId=habitId;
  $("milestoneHabitName").textContent=habit.name;
  $("milestoneForm").reset();
  $("milestoneType").value="completions";
  $("milestoneTarget").value="7";
  $("milestoneModal").classList.remove("hidden");
  $("milestoneTarget").focus();
}

function closeMilestoneForm(){$("milestoneModal").classList.add("hidden")}

function updateMilestoneTarget(){
  const isRate=$("milestoneType").value==="monthly_rate";
  $("milestoneTarget").max=isRate?"100":"100000";
  $("milestoneTarget").value=isRate?"90":"7";
}

async function saveMilestone(event){
  event.preventDefault();
  try{
    const result=await api(`/api/habits/${selectedMilestoneHabitId}/milestones`,"POST",{
      milestone_type:$("milestoneType").value,target:Number($("milestoneTarget").value),month:state.month
    });
    closeMilestoneForm();
    await loadData();
    toast(result.achieved?"Milestone added and already achieved!":"Milestone added.");
  }catch(error){toast(error.message)}
}

async function deleteMilestone(habitId,milestoneId){
  if(!confirm("Remove this milestone?"))return;
  try{await api(`/api/habits/${habitId}/milestones/${milestoneId}`,"DELETE");await loadData();toast("Milestone removed.")}catch(error){toast(error.message)}
}

function renderHabitReminders(){
  const analytics=state.habit_analytics||{};
  const today=localDate();
  const weekday=(new Date(`${today}T12:00:00`).getDay()+6)%7;
  const now=new Date().toTimeString().slice(0,5);
  const due=state.habits.filter(habit=>{
    if(!habit.reminder_enabled||habit.reminder_time>now)return false;
    if(habit.reminder_days.length&&!habit.reminder_days.includes(weekday))return false;
    if(habit.metrics.last_completed_date===today)return false;
    return habit.schedule_type==="daily"||habit.flexible_schedule||
      (habit.schedule_type==="weekly"&&habit.schedule_days.includes(weekday))||
      (habit.schedule_type==="monthly"&&habit.schedule_days.includes(Math.min(Number(today.slice(-2)),monthDays(Number(today.slice(0,4))+"-"+today.slice(5,7)))));
  });
  const banner=$("habitReminderBanner");
  banner.classList.toggle("hidden",due.length===0);
  $("habitReminderList").innerHTML=due.map(habit=>`<span>${escapeHtml(habit.icon)} ${escapeHtml(habit.reminder_message||habit.name)}</span>`).join("");
  if(typeof Notification==="undefined"||Notification.permission!=="granted")return;
  for(const habit of due){
    const key=`quiet-progress-reminder-${habit.id}-${today}`;
    let alreadySent=sentHabitReminders.has(key);
    try{alreadySent=alreadySent||localStorage.getItem(key)==="1"}catch(error){console.warn("Could not read the habit reminder state.",error)}
    if(alreadySent)continue;
    try{
      new Notification(`${habit.icon} ${habit.name}`,{body:habit.reminder_message||"It’s time for your scheduled habit."});
      sentHabitReminders.add(key);
      try{localStorage.setItem(key,"1")}catch(error){console.warn("Could not save the habit reminder state.",error)}
    }catch(error){console.warn("Could not display a habit reminder notification.",error)}
  }
}

async function enableHabitNotifications(){
  if(typeof Notification==="undefined"){
    toast("Browser notifications are not supported. In-app reminders will still appear while the app is open.");return;
  }
  if(Notification.permission==="granted"){
    toast("Browser reminders are enabled while Quiet Progress is open.");renderHabitReminders();return;
  }
  if(Notification.permission==="denied"){
    toast("Notifications are blocked in browser settings. In-app reminders remain available.");return;
  }
  try{
    const permission=await Notification.requestPermission();
    toast(permission==="granted"?"Browser reminders enabled.":"Permission not granted; in-app reminders remain available.");
    renderHabitReminders();
  }catch(error){toast("Could not request notification permission. In-app reminders remain available.")}
}
function taskPriorityOrder(task){return ({Urgent:0,High:1,Medium:2,Low:3})[task.priority]??4}
function taskSort(tasks,sort){
  return tasks.slice().sort((a,b)=>{
    if(sort==="priority")return taskPriorityOrder(a)-taskPriorityOrder(b)||(a.due_date||"9999").localeCompare(b.due_date||"9999");
    if(sort==="created")return (b.created_at||"").localeCompare(a.created_at||"");
    if(sort==="updated")return (b.updated_at||"").localeCompare(a.updated_at||"");
    if(sort==="title")return a.title.localeCompare(b.title,undefined,{sensitivity:"base"});
    if(sort==="status")return a.status.localeCompare(b.status)||a.title.localeCompare(b.title);
    return (a.due_date||"9999-12-31").localeCompare(b.due_date||"9999-12-31")||taskPriorityOrder(a)-taskPriorityOrder(b);
  });
}
function filterTaskRows(tasks){
  const query=($("taskSearch").value||"").trim().toLocaleLowerCase();
  const status=$("taskStatusFilter").value,priority=$("taskPriorityFilter").value,category=$("taskCategoryFilter").value,dueFilter=$("taskDueFilter").value;
  const today=localDate(),weekEnd=new Date(`${today}T12:00:00`);weekEnd.setDate(weekEnd.getDate()+(7-weekEnd.getDay())%7);
  const weekEndString=localDate(weekEnd);
  const nextWeek=new Date(`${today}T12:00:00`);nextWeek.setDate(nextWeek.getDate()+7);
  const nextWeekString=localDate(nextWeek);
  const filtered=tasks.filter(task=>{
    if(status!=="All"&&task.status!==status)return false;
    if(priority!=="All"&&task.priority!==priority)return false;
    if(category!=="All"&&task.category!==category)return false;
    if(query&&!`${task.title} ${task.description} ${task.category} ${task.notes} ${(task.tags||[]).join(" ")}`.toLocaleLowerCase().includes(query))return false;
    if(dueFilter==="overdue"&&(!task.due_date||task.due_date>=today||["Completed","Cancelled"].includes(task.status)))return false;
    if(dueFilter==="today"&&(task.due_date!==today||["Completed","Cancelled"].includes(task.status)))return false;
    if(dueFilter==="week"&&(!task.due_date||task.due_date<today||task.due_date>weekEndString||["Completed","Cancelled"].includes(task.status)))return false;
    if(dueFilter==="upcoming"&&(!task.due_date||task.due_date<=today||task.due_date>nextWeekString||["Completed","Cancelled"].includes(task.status)))return false;
    if(dueFilter==="none"&&task.due_date)return false;
    if(dueFilter==="completed"&&task.status!=="Completed")return false;
    return true;
  });
  return taskSort(filtered,$("taskSort").value);
}
function taskCardHtml(task,compact=false,draggable=false){
  const overdue=task.due_date&&task.due_date<localDate()&&!["Completed","Cancelled"].includes(task.status);
  const subtaskText=task.subtask_total?`<span class="task-subtask-count">${task.subtask_completed}/${task.subtask_total} checklist</span>`:"";
  const tagHtml=(task.tags||[]).map(tag=>`<span class="task-tag">${escapeHtml(tag)}</span>`).join("");
  const relatedRecord=task.related_tracker?(state.task_related_records?.[task.related_tracker]||[]).find(item=>item.id===task.related_id):null;
  const relatedText=relatedRecord?` · Related: ${escapeHtml(relatedRecord.name)}`:"";
  return `<article class="task-item priority-${task.priority.toLowerCase()} ${task.status==="Completed"?"task-completed":""}" ${draggable?`draggable="true" ondragstart="startTaskDrag(event,${task.id})"`:""}>
    <div class="task-item-main"><div class="task-item-heading"><button class="task-title task-title-button" type="button" onclick="openTaskForm(${task.id})">${escapeHtml(task.title)}</button><span class="task-priority-chip ${task.priority.toLowerCase()}">${escapeHtml(task.priority)}</span></div>
      <div class="task-meta">${escapeHtml(task.category||"Personal")} ${task.description?`· ${escapeHtml(task.description)}`:""}${relatedText}</div>
      <div class="task-chip-row">${tagHtml}${subtaskText}</div></div>
    ${compact?"":`<div class="task-date ${overdue?"overdue":""}"><small>${overdue?"Overdue":task.due_date?"Due":"Deadline"}</small><span>${task.due_date?formatDate(task.due_date):"No due date"}</span></div>`}
    <select aria-label="Status for ${escapeHtml(task.title)}" value="${escapeHtml(task.status)}" onchange="changeStatus(${task.id},this.value)">${["Not Started","In Progress","On Hold","Completed","Cancelled"].map(status=>`<option ${task.status===status?"selected":""}>${status}</option>`).join("")}</select>
    <div class="task-actions"><button type="button" class="task-action-btn" aria-label="View or edit ${escapeHtml(task.title)}" title="View / edit" onclick="openTaskForm(${task.id})">↗</button><button type="button" class="task-action-btn" aria-label="Duplicate ${escapeHtml(task.title)}" title="Duplicate" onclick="duplicateTask(${task.id})">⧉</button><button type="button" class="task-action-btn" aria-label="Archive ${escapeHtml(task.title)}" title="Archive" onclick="archiveTask(${task.id})">▣</button><button type="button" class="task-action-btn task-delete-action" aria-label="Delete ${escapeHtml(task.title)}" title="Delete" onclick="removeTask(${task.id})">×</button></div>
  </article>`;
}
function renderTaskInsights(){
  const analytics=state.task_analytics||{};
  const groups=[
    ["taskTodayList","taskTodayCount",analytics.today_priorities||[],"No priority objectives due today.",analytics.due_today],
    ["taskUpcomingList","taskUpcomingCount",analytics.upcoming_tasks||[],"No upcoming deadlines in the next seven days.",analytics.upcoming],
    ["taskOverdueList","taskOverdueCount",analytics.overdue_tasks||[],"No overdue tasks. Nice work.",analytics.overdue],
    ["taskRecentList","taskRecentCount",analytics.recently_completed||[],"Completed tasks will appear here.",(analytics.recently_completed||[]).length]
  ];
  for(const [listId,countId,items,empty,count] of groups){
    $(countId).textContent=count??items.length;
    $(listId).innerHTML=items.length?items.map(task=>`<button type="button" class="task-insight-row" onclick="openTaskForm(${task.id})"><span class="task-priority-dot ${task.priority.toLowerCase()}"></span><span>${escapeHtml(task.title)}<small>${task.due_date?formatDate(task.due_date):task.status}</small></span><b>${task.status==="Completed"?"✓":task.priority}</b></button>`).join(""):`<p class="task-empty-note">${empty}</p>`;
  }
}
function renderTaskAnalytics(){
  const analytics=state.task_analytics||{};
  $("taskAnalyticsSummary").textContent="Historical output uses recorded completion timestamps.";
  $("taskDueWeekStat").textContent=analytics.due_week||0;
  $("taskCompletedWeekStat").textContent=analytics.completed_this_week||0;
  $("taskCompletedMonthStat").textContent=analytics.completed_this_month||0;
  $("taskAverageTimeStat").textContent=analytics.average_completion_days===null?"—":`${analytics.average_completion_days}d`;
  drawTaskChart("taskStatusChart",analytics.completion_by_status||[],"status","total");
  drawTaskChart("taskDailyChart",analytics.daily_trend||[],"label","completed");
  drawTaskChart("taskWeeklyChart",analytics.weekly_trend||[],"label","completed");
  drawTaskChart("taskMonthlyChart",analytics.monthly_trend||[],"label","completed");
  drawTaskChart("taskOverdueTrendChart",analytics.overdue_trend||[],"label","overdue");
  $("taskCategoryAnalytics").innerHTML=(analytics.category_rates||[]).map(item=>`<div class="task-breakdown-row"><span>${escapeHtml(item.category)}</span><div class="task-breakdown-track"><i style="width:${item.rate}%"></i></div><b>${item.completed}/${item.total}</b></div>`).join("")||'<p class="task-empty-note">Add objectives to see category performance.</p>';
  const activeTotal=Math.max(0,(analytics.total||0)-(analytics.cancelled||0));
  $("taskPriorityAnalytics").innerHTML=(analytics.priority_distribution||[]).map(item=>`<div class="task-breakdown-row"><span><i class="task-priority-dot ${item.priority.toLowerCase()}"></i>${item.priority}</span><div class="task-breakdown-track priority-track"><i class="${item.priority.toLowerCase()}" style="width:${activeTotal?Math.round(item.total/activeTotal*100):0}%"></i></div><b>${item.completed}/${item.total}</b></div>`).join("");
}
function drawTaskChart(id,items,labelKey,valueKey){
  const canvas=$(id),ctx=canvas.getContext("2d"),width=Math.max(160,canvas.clientWidth),height=180,ratio=window.devicePixelRatio||1;
  canvas.width=width*ratio;canvas.height=height*ratio;canvas.style.height=`${height}px`;ctx.scale(ratio,ratio);ctx.clearRect(0,0,width,height);
  const pad={left:32,right:10,top:15,bottom:32},plotHeight=height-pad.top-pad.bottom,plotWidth=width-pad.left-pad.right;
  const max=Math.max(1,...items.map(item=>Number(item[valueKey])||0));
  ctx.font="9px Segoe UI, Arial";ctx.strokeStyle="rgba(132,152,195,.14)";ctx.fillStyle="#8290a8";
  for(let tick=0;tick<=4;tick++){const y=pad.top+plotHeight*tick/4;ctx.beginPath();ctx.moveTo(pad.left,y);ctx.lineTo(width-pad.right,y);ctx.stroke();ctx.fillText(String(Math.round(max*(4-tick)/4)),4,y+3)}
  const group=plotWidth/Math.max(items.length,1),barWidth=Math.min(25,group*.55);
  items.forEach((item,index)=>{
    const value=Number(item[valueKey])||0,x=pad.left+group*index+(group-barWidth)/2,barHeight=value/max*plotHeight;
    const gradient=ctx.createLinearGradient(0,pad.top+plotHeight-barHeight,0,pad.top+plotHeight);gradient.addColorStop(0,"#35f0d0");gradient.addColorStop(1,"#3589ff");
    ctx.fillStyle=gradient;ctx.fillRect(x,pad.top+plotHeight-barHeight,barWidth,barHeight);
    ctx.fillStyle="#b7c3d7";ctx.textAlign="center";ctx.fillText(String(item[labelKey]||"").slice(0,7),x+barWidth/2,height-10);
  });
  ctx.textAlign="left";
}
function refreshTaskCategoryOptions(){
  const categories=state.task_categories||["Personal","Work","Health","Fitness","Learning","Finance","Household","Projects","Other"];
  const selected=$("taskCategoryFilter").value;
  $("taskCategoryFilter").innerHTML='<option value="All">All categories</option>'+categories.map(category=>`<option value="${escapeHtml(category)}">${escapeHtml(category)}</option>`).join("");
  if(categories.includes(selected))$("taskCategoryFilter").value=selected;
  $("taskCategoryOptions").innerHTML=categories.map(category=>`<option value="${escapeHtml(category)}"></option>`).join("");
}
function renderTaskCalendar(tasks){
  const [year,month]=taskCalendarMonth.split("-").map(Number),first=new Date(year,month-1,1,12),days=new Date(year,month,0).getDate(),offset=(first.getDay()+6)%7;
  $("taskCalendarTitle").textContent=first.toLocaleDateString("en-PH",{month:"long",year:"numeric"});
  const cells=Array.from({length:offset},()=>'<div class="task-calendar-day calendar-day-empty"></div>');
  for(let day=1;day<=days;day++){
    const key=`${taskCalendarMonth}-${String(day).padStart(2,"0")}`,dayTasks=tasks.filter(task=>task.due_date===key);
    cells.push(`<div class="task-calendar-day ${key===localDate()?"is-today":""}"><div class="task-calendar-day-head"><span>${day}</span><button type="button" aria-label="Add task due ${key}" onclick="openTaskForm(null,'${key}')">+</button></div>${dayTasks.slice(0,3).map(task=>`<button type="button" class="task-calendar-task ${task.priority.toLowerCase()} ${task.status==="Completed"?"is-complete":""}" title="${escapeHtml(task.title)}" onclick="openTaskForm(${task.id})">${escapeHtml(task.title)}</button>`).join("")}${dayTasks.length>3?`<small>+${dayTasks.length-3} more</small>`:""}</div>`);
  }
  $("taskCalendarGrid").innerHTML=cells.join("");
}
function renderArchivedTasks(){
  const tasks=state.archived_tasks||[];
  $("archivedTaskList").innerHTML=tasks.length?tasks.map(task=>`<div class="archived-task-row"><span>${escapeHtml(task.title)} <small>${escapeHtml(task.status)} · ${escapeHtml(task.category)}</small></span><button type="button" class="secondary-btn" onclick="restoreTask(${task.id})">Restore</button></div>`).join(""):'<p class="task-empty-note">No archived objectives.</p>';
}
function renderTasks(){
  const tasks=state.tasks||[],analytics=state.task_analytics||{};
  $("taskTotal").textContent=analytics.total||0;$("taskDone").textContent=analytics.completed||0;$("taskDoing").textContent=analytics.in_progress||0;$("taskNotStarted").textContent=analytics.not_started||0;$("taskPending").textContent=analytics.pending||0;$("taskDueToday").textContent=analytics.due_today||0;$("taskOverdue").textContent=analytics.overdue||0;$("taskUrgent").textContent=analytics.urgent||0;$("taskHighPriority").textContent=analytics.high_priority||0;
  $("taskPct").textContent=`${analytics.completion_rate||0}%`;$("taskBar").style.width=`${analytics.completion_rate||0}%`;
  $("taskProgressTrack").setAttribute("aria-valuenow",String(analytics.completion_rate||0));
  $("taskProgressCaption").textContent=`${analytics.completed||0} completed of ${Math.max(0,(analytics.total||0)-(analytics.cancelled||0))} active tasks · ${analytics.cancelled||0} cancelled`;
  refreshTaskCategoryOptions();
  const filtered=filterTaskRows(tasks),counts={};
  tasks.forEach(task=>counts[task.category||"Personal"]=(counts[task.category||"Personal"]||0)+1);
  $("taskSummary").innerHTML=Object.entries(counts).sort(([a],[b])=>a.localeCompare(b)).map(([category,count])=>`<div class="summary-pill">${escapeHtml(category)} <b>${count}</b></div>`).join("")||'<span class="task-meta">Your task categories will appear here.</span>';
  const empty='<p class="task-empty-note">No objectives match these filters. Add a task or clear the filters.</p>';
  $("taskList").innerHTML=filtered.length?filtered.map(task=>taskCardHtml(task,taskView==="compact")).join(""):empty;
  $("taskList").classList.toggle("task-list-compact",taskView==="compact");
  const columns=["Not Started","In Progress","On Hold","Completed","Cancelled"];
  $("taskKanban").innerHTML=columns.map(status=>`<section class="task-kanban-column" ondragover="allowTaskDrop(event)" ondrop="dropTask(event,'${status}')"><div class="task-kanban-heading"><h4>${status}</h4><span>${filtered.filter(task=>task.status===status).length}</span></div><div class="task-kanban-cards">${filtered.filter(task=>task.status===status).map(task=>taskCardHtml(task,true,true)).join("")||'<p class="task-empty-note">Drop an objective here.</p>'}</div></section>`).join("");
  renderTaskCalendar(filtered);
  renderTaskInsights();renderTaskAnalytics();renderArchivedTasks();
  $("taskList").classList.toggle("hidden",taskView!=="list"&&taskView!=="compact");
  $("taskKanban").classList.toggle("hidden",taskView!=="kanban");
  $("taskCalendarView").classList.toggle("hidden",taskView!=="calendar");
  document.querySelectorAll("[data-task-view]").forEach(button=>button.classList.toggle("active",button.dataset.taskView===taskView));
  $("archivedTasksPanel").classList.toggle("hidden",!showArchivedTasks);
  $("archivedTasksPanel").setAttribute("aria-expanded",String(showArchivedTasks));
}
function setTaskView(view){taskView=view;renderTasks()}
function clearTaskFilters(){
  $("taskSearch").value="";$("taskStatusFilter").value="All";$("taskPriorityFilter").value="All";$("taskCategoryFilter").value="All";$("taskDueFilter").value="All";$("taskSort").value="due";renderTasks();
}
function shiftTaskCalendar(offset){taskCalendarMonth=monthOffset(taskCalendarMonth,offset);renderTasks()}
function toggleArchivedTasks(){showArchivedTasks=!showArchivedTasks;renderTasks()}
function startTaskDrag(event,id){event.dataTransfer.setData("text/plain",String(id));event.dataTransfer.effectAllowed="move"}
function allowTaskDrop(event){event.preventDefault();event.dataTransfer.dropEffect="move"}
async function dropTask(event,status){event.preventDefault();const id=Number(event.dataTransfer.getData("text/plain"));if(id)await changeStatus(id,status)}
function monthOffset(value,offset){let [year,month]=value.split("-").map(Number);let dateValue=new Date(year,month-1+offset,1);return `${dateValue.getFullYear()}-${String(dateValue.getMonth()+1).padStart(2,"0")}`}
function selectedMonthRange(){let [year,month]=state.month.split("-").map(Number);return {start:`${state.month}-01`,end:`${state.month}-${String(new Date(year,month,0).getDate()).padStart(2,"0")}`}}
async function loadFinanceData(){
  const month=state.month;
  if(transactionFilterMonth!==month){
    const [year,number]=month.split("-").map(Number);
    $("transactionStartDate").value=`${month}-01`;
    $("transactionEndDate").value=`${month}-${String(new Date(year,number,0).getDate()).padStart(2,"0")}`;
    transactionFilterMonth=month;
  }
  const range=selectedMonthRange();
  const cashStart=monthOffset(month,-5)+"-01";
  const cashFlowRequest=api("/api/finance/reports","POST",{start:cashStart,end:range.end});
  const [summary,budget,wallets,goals,transactions,recurring,notifications,transfers,calendar,forecast,cashFlow]=await Promise.all([
    api("/api/finance/summary?month="+month),
    api("/api/finance/budget?month="+month),
    api("/api/finance/wallets"),
    api("/api/finance/savings/goals"),
    api("/api/finance/transactions?limit=2000"),
    api("/api/finance/recurring"),
    api("/api/finance/notifications"),
    api("/api/finance/wallet-transfers"),
    api("/api/finance/calendar?month="+month),
    api("/api/finance/forecast?month="+month),
    cashFlowRequest
  ]);
  financeData={summary,budget,wallets,goals,transactions,recurring,notifications,transfers,calendar:calendar.events,forecast,cashFlow};
  renderBudget();
  renderFinanceTransactions(transactions);
  renderBudgetPlanning();
  renderSavings();
  renderWallets();
  renderRecurring();
  renderNotifications();
  if(activeFinancePanel==="calendar")renderCalendar();
  if(activeFinancePanel==="transactions")filterFinanceTransactions();
  if(activeFinancePanel==="reports"&&$("reportPreset").value!=="custom"){
    setReportRange();
    await runFinancialReport();
  }
}

function renderBudget(){
  const summary=financeData.summary;
  if(!summary)return;
  $("budgetIncome").textContent=formatMoney(summary.income_cents);
  $("budgetExpenses").textContent=formatMoney(summary.expense_cents);
  $("budgetBalance").textContent=formatMoney(summary.net_cents);
  $("budgetBalance").classList.toggle("negative",summary.net_cents<0);
  $("budgetTransactionCount").textContent=summary.transaction_count;
  $("budgetRemaining").textContent=summary.remaining_budget_cents===null?"Not set":formatMoney(summary.remaining_budget_cents);
  $("budgetRemaining").classList.toggle("negative",summary.remaining_budget_cents!==null&&summary.remaining_budget_cents<0);
  $("budgetUtilization").textContent=summary.budget_cents===null?"Set a monthly budget":`${financeData.budget.percent}% of budget used`;
  $("incomeComparison").textContent=compareLabel(summary.income_cents,summary.previous_month.income_cents);
  $("expenseComparison").textContent=compareLabel(summary.expense_cents,summary.previous_month.expense_cents);
  drawComparisonChart(summary);
  drawCategoryChart("categoryChart",summary.categories);
  drawCashFlowChart(financeData.cashFlow.monthly);
  renderForecast(financeData.forecast);
  const recent=financeData.transactions.slice(0,5);
  $("financeRecentTransactions").innerHTML=recent.length?recent.map(transactionRowMarkup).join(""):'<p class="budget-empty">No transactions yet. Add your first income or expense.</p>';
  renderCalendar();
}

function compareLabel(current,previous){
  if(!previous)return "No activity last month";
  const difference=current-previous;
  const percent=Math.round(Math.abs(difference)*100/previous);
  return `${difference>0?"↑":difference<0?"↓":"→"} ${percent}% vs last month`;
}

function setupFinanceCanvas(id,height){
  const canvas=$(id);
  const width=Math.max(canvas.clientWidth,260);
  const ratio=window.devicePixelRatio||1;
  canvas.style.height=`${height}px`;
  canvas.width=width*ratio;
  canvas.height=height*ratio;
  const context=canvas.getContext("2d");
  context.scale(ratio,ratio);
  context.clearRect(0,0,width,height);
  context.font="11px Segoe UI, Arial";
  context.fillStyle="#8290a8";
  context.strokeStyle="rgba(132,152,195,.14)";
  return {context,width,height};
}

function drawComparisonChart(summary){
  const {context:ctx,width:w,height:h}=setupFinanceCanvas("incomeExpenseChart",220);
  const top=30,bottom=35,left=42,right=14,plotH=h-top-bottom,plotW=w-left-right;
  const values=[summary.previous_month.income_cents,summary.income_cents,summary.previous_month.expense_cents,summary.expense_cents];
  const max=Math.max(1,...values);
  for(let i=0;i<4;i++){const y=top+plotH*i/3;ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(w-right,y);ctx.stroke();ctx.fillText(formatMoney(Math.round(max*(1-i/3))),2,y+4)}
  const groupWidth=plotW/2,barWidth=Math.min(34,groupWidth*.22);
  const groups=[{label:"Income",color:"#35f0d0",previous:summary.previous_month.income_cents,current:summary.income_cents},{label:"Expenses",color:"#f45bce",previous:summary.previous_month.expense_cents,current:summary.expense_cents}];
  groups.forEach((group,index)=>{
    const center=left+groupWidth*(index+.5);
    [group.previous,group.current].forEach((value,i)=>{
      const barH=value/max*plotH,x=center+(i?4-barWidth:-4)-barWidth;
      ctx.fillStyle=group.color;ctx.globalAlpha=i?.95:.4;
      ctx.fillRect(x,top+plotH-barH,barWidth,barH);
    });
    ctx.globalAlpha=1;ctx.fillStyle="#c6d0e2";ctx.fillText(group.label,center-24,h-8);
  });
  ctx.fillStyle="#8290a8";ctx.fillRect(w-135,12,8,8);ctx.fillText("Last month",w-122,20);
  ctx.globalAlpha=.4;ctx.fillRect(w-65,12,8,8);ctx.globalAlpha=1;ctx.fillText("Current",w-52,20);
}

function drawCategoryChart(canvasId,categories){
  const {context:ctx,width:w,height:h}=setupFinanceCanvas(canvasId,220);
  if(!categories.length){ctx.fillStyle="#8290a8";ctx.fillText("No expense data for this period yet.",18,42);return}
  const max=categories.reduce((value,item)=>Math.max(value,item.amount_cents),1);
  const items=categories.slice(0,6),rowHeight=Math.min(31,(h-20)/items.length);
  items.forEach((item,index)=>{
    const y=16+index*rowHeight;
    ctx.fillStyle="#c5cee0";ctx.fillText(item.category.length>19?item.category.slice(0,18)+"…":item.category,14,y+11);
    const x=Math.min(145,w*.38),barWidth=Math.max(30,w-x-95);
    ctx.fillStyle="#1d2637";ctx.fillRect(x,y,barWidth,8);
    const gradient=ctx.createLinearGradient(x,0,x+barWidth,0);gradient.addColorStop(0,"#35f0d0");gradient.addColorStop(1,"#7969ff");
    ctx.fillStyle=gradient;ctx.fillRect(x,y,barWidth*item.amount_cents/max,8);
    ctx.fillStyle="#9aa7bf";ctx.fillText(formatMoney(item.amount_cents),x+barWidth+8,y+8);
  });
}

function drawCashFlowChart(months){
  const {context:ctx,width:w,height:h}=setupFinanceCanvas("cashFlowChart",190);
  const rows=months||[];
  if(!rows.length){ctx.fillStyle="#8290a8";ctx.fillText("Add transactions to see cash flow history.",18,42);return}
  const left=34,right=16,top=18,bottom=29,plotW=w-left-right,plotH=h-top-bottom;
  const values=rows.map(row=>row.income_cents-row.expense_cents),max=Math.max(1,...values.map(Math.abs));
  const zeroY=top+plotH/2;
  ctx.strokeStyle="rgba(132,152,195,.2)";ctx.beginPath();ctx.moveTo(left,zeroY);ctx.lineTo(w-right,zeroY);ctx.stroke();
  ctx.strokeStyle="#39a9ff";ctx.lineWidth=2;ctx.beginPath();
  values.forEach((value,index)=>{const x=left+(rows.length===1?plotW/2:index*plotW/(rows.length-1)),y=zeroY-value/max*(plotH/2-.5);index?ctx.lineTo(x,y):ctx.moveTo(x,y)});
  ctx.stroke();ctx.fillStyle="#35f0d0";
  values.forEach((value,index)=>{const x=left+(rows.length===1?plotW/2:index*plotW/(rows.length-1)),y=zeroY-value/max*(plotH/2-.5);ctx.beginPath();ctx.arc(x,y,3,0,Math.PI*2);ctx.fill();ctx.fillStyle="#8290a8";ctx.fillText(rows[index].month.slice(5),x-5,h-8);ctx.fillStyle="#35f0d0"});
}

function renderForecast(forecast){
  const box=$("forecastContent");
  if(!forecast.available){box.innerHTML=`<p class="budget-empty">${escapeHtml(forecast.message)}</p>`;return}
  const remaining=forecast.estimated_remaining_budget_cents===null?"No budget set":formatMoney(forecast.estimated_remaining_budget_cents);
  box.innerHTML=`<div class="forecast-metrics"><div><span>Average daily spend</span><strong>${formatMoney(forecast.average_daily_spending_cents)}</strong></div><div><span>Projected monthly expenses</span><strong>${formatMoney(forecast.projected_monthly_expenses_cents)}</strong></div><div><span>Projected end balance</span><strong>${formatMoney(forecast.projected_end_balance_cents)}</strong></div><div><span>Estimated budget left</span><strong>${remaining}</strong></div></div><p class="forecast-explanation">${escapeHtml(forecast.explanation)} Estimates are trends, not guarantees.</p>`;
}

function transactionRowMarkup(transaction){
  const sign=transaction.kind==="income"?"+":"−";
  const wallet=transaction.wallet_name||"Unassigned";
  const related=transaction.related_tracker?`<small>Related: ${escapeHtml(transaction.related_tracker)} · ${escapeHtml(transaction.related_reference)}</small>`:"";
  return `<div class="transaction-row ${transaction.kind}"><div class="transaction-icon" aria-hidden="true">${transaction.kind==="income"?"↗":"↘"}</div><button type="button" class="transaction-description transaction-open" onclick="openTransactionDetails(${transaction.id})"><strong>${escapeHtml(transaction.title)}</strong><span>${escapeHtml(transaction.category)} · ${formatDate(transaction.transaction_date)}</span></button><div class="transaction-meta">${escapeHtml(transaction.payment_method||"Other")}<small>${escapeHtml(wallet)}</small>${related}</div><strong class="transaction-amount">${sign}${formatMoney(transaction.amount_cents)}</strong><div class="transaction-actions"><button type="button" class="mini-action" aria-label="Edit ${escapeHtml(transaction.title)}" onclick="editTransaction(${transaction.id})">✎</button><button type="button" class="delete-btn" aria-label="Delete ${escapeHtml(transaction.title)}" onclick="deleteFinanceTransaction(${transaction.id})">×</button></div></div>`;
}

function renderFinanceTransactions(transactions){
  const list=$("financeTransactionList");
  if(!list)return;
  const start=$("transactionStartDate").value,end=$("transactionEndDate").value;
  $("transactionCountLabel").textContent=`${transactions.length} transaction${transactions.length===1?"":"s"}${start||end?` · ${start||"Any date"} to ${end||"Any date"}`:""}`;
  list.innerHTML=transactions.length?transactions.map(transactionRowMarkup).join(""):'<p class="budget-empty">No transactions match these filters.</p>';
  const categories=[...new Set(transactions.map(item=>item.category).filter(Boolean))].sort();
  const select=$("transactionCategoryFilter"),selected=select.value;
  select.innerHTML='<option value="">All categories</option>'+categories.map(category=>`<option value="${escapeHtml(category)}">${escapeHtml(category)}</option>`).join("");
  select.value=categories.includes(selected)?selected:"";
  const walletSelect=$("transactionWalletFilter"),selectedWallet=walletSelect.value;
  walletSelect.innerHTML='<option value="">All accounts</option>'+financeData.wallets.map(wallet=>`<option value="${wallet.id}">${escapeHtml(wallet.name)}</option>`).join("");
  walletSelect.value=financeData.wallets.some(wallet=>String(wallet.id)===selectedWallet)?selectedWallet:"";
}

let transactionFilterTimer;
function filterFinanceTransactions(){
  clearTimeout(transactionFilterTimer);
  transactionFilterTimer=setTimeout(async()=>{
    const start=$("transactionStartDate").value,end=$("transactionEndDate").value;
    const params=new URLSearchParams({sort:$("transactionSort").value,limit:"2000"});
    if(start||end){if(start)params.set("start",start);if(end)params.set("end",end)}
    else params.set("month",state.month);
    if($("transactionSearch").value.trim())params.set("q",$("transactionSearch").value.trim());
    if($("transactionTypeFilter").value)params.set("kind",$("transactionTypeFilter").value);
    if($("transactionCategoryFilter").value)params.set("category",$("transactionCategoryFilter").value);
    if($("transactionPaymentFilter").value)params.set("payment_method",$("transactionPaymentFilter").value);
    if($("transactionWalletFilter").value)params.set("wallet_id",$("transactionWalletFilter").value);
    try{renderFinanceTransactions(await api("/api/finance/transactions?"+params.toString()))}catch(error){toast(error.message)}
  },180);
}

function populateTransactionChoices(){
  $("financeTransactionPayment").innerHTML=paymentMethods.map(value=>`<option>${value}</option>`).join("");
  $("financeTransactionWallet").innerHTML='<option value="">Unassigned</option>'+financeData.wallets.map(wallet=>`<option value="${wallet.id}">${escapeHtml(wallet.name)} · ${formatMoney(wallet.balance_cents)}</option>`).join("");
  const walletOptions=financeData.wallets.map(wallet=>`<option value="${wallet.id}">${escapeHtml(wallet.name)}</option>`).join("");
  $("savingsEntryWallet").innerHTML='<option value="">No wallet link</option>'+walletOptions;
  $("recurringPayment").innerHTML=paymentMethods.map(value=>`<option>${value}</option>`).join("");
  $("recurringWallet").innerHTML='<option value="">Unassigned</option>'+walletOptions;
  $("transferFrom").innerHTML=walletOptions;
  $("transferTo").innerHTML=walletOptions;
}

function updateTransactionCategories(){
  const kind=$("financeTransactionKind").value;
  const categories=kind==="income"?incomeCategories:expenseCategories;
  $("financeCategoryOptions").innerHTML=[...new Set([...categories,...financeData.transactions.map(item=>item.category)])].filter(Boolean).map(value=>`<option value="${escapeHtml(value)}"></option>`).join("");
  const category=$("financeTransactionCategory");
  if(!category.value||category.value==="Other Expenses"||category.value==="Other Income")category.value=categories[0];
}

function monthDateLimits(inputId){
  const today=localDate();
  $(inputId).value=today.slice(0,7)===state.month?today:`${state.month}-01`;
}

function openTransactionForm(transaction=null){
  editingTransactionId=transaction?transaction.id:null;
  $("transactionModalTitle").textContent=transaction?"Edit transaction":"Add transaction";
  $("transactionSubmit").textContent=transaction?"Save changes":"Save transaction";
  $("financeTransactionKind").value=transaction?.kind||"expense";
  $("financeTransactionTitle").value=transaction?.title||"";
  $("financeTransactionCategory").value=transaction?.category||"Food and Groceries";
  $("financeTransactionAmount").value=transaction?transaction.amount:"";
  $("financeTransactionPayment").value=transaction?.payment_method||"Cash";
  monthDateLimits("financeTransactionDate");
  $("financeTransactionDate").value=transaction?.transaction_date||$("financeTransactionDate").value;
  $("financeTransactionNotes").value=transaction?.notes||"";
  $("financeRelatedTracker").value=transaction?.related_tracker||"";
  $("financeRelatedReference").value=transaction?.related_reference||"";
  populateTransactionChoices();
  $("financeTransactionPayment").value=transaction?.payment_method||"Cash";
  $("financeTransactionWallet").value=transaction?.wallet_id||"";
  updateTransactionCategories();
  $("transactionModal").classList.remove("hidden");
  $("financeTransactionTitle").focus();
}

function closeTransactionForm(){$("transactionModal").classList.add("hidden")}
async function saveFinanceTransaction(event){
  event.preventDefault();
  const payload={
    kind:$("financeTransactionKind").value,
    title:$("financeTransactionTitle").value,
    category:$("financeTransactionCategory").value,
    amount:$("financeTransactionAmount").value,
    payment_method:$("financeTransactionPayment").value,
    wallet_id:$("financeTransactionWallet").value||null,
    transaction_date:$("financeTransactionDate").value,
    notes:$("financeTransactionNotes").value,
    related_tracker:$("financeRelatedTracker").value,
    related_reference:$("financeRelatedReference").value
  };
  try{
    if(editingTransactionId)await api(`/api/finance/transactions/${editingTransactionId}`,"PATCH",payload);
    else await api("/api/budget/transactions","POST",payload);
    closeTransactionForm();
    await loadData();
    toast(editingTransactionId?"Transaction updated.":"Transaction recorded.");
    editingTransactionId=null;
  }catch(error){toast(error.message)}
}

async function editTransaction(id){
  try{openTransactionForm(await api(`/api/finance/transactions/${id}`))}catch(error){toast(error.message)}
}
async function deleteFinanceTransaction(id){
  if(!confirm("Delete this transaction?"))return;
  try{await api(`/api/budget/transactions/${id}`,"DELETE");await loadData();toast("Transaction deleted.")}catch(error){toast(error.message)}
}
async function openTransactionDetails(id){
  try{
    const transaction=await api(`/api/finance/transactions/${id}`);
    selectedDetailTransaction=transaction;
    $("transactionDetailsContent").innerHTML=`<div class="detail-amount ${transaction.kind}">${transaction.kind==="income"?"+":"−"}${formatMoney(transaction.amount_cents)}</div><dl><div><dt>Type</dt><dd>${transaction.kind==="income"?"Income":"Expense"}</dd></div><div><dt>Category</dt><dd>${escapeHtml(transaction.category)}</dd></div><div><dt>Date</dt><dd>${formatDate(transaction.transaction_date)}</dd></div><div><dt>Payment</dt><dd>${escapeHtml(transaction.payment_method)}</dd></div><div><dt>Account</dt><dd>${escapeHtml(transaction.wallet_name||"Unassigned")}</dd></div><div><dt>Related tracker</dt><dd>${escapeHtml(transaction.related_tracker||"—")}</dd></div><div><dt>Related record</dt><dd>${escapeHtml(transaction.related_reference||"—")}</dd></div><div><dt>Notes</dt><dd>${escapeHtml(transaction.notes||"—")}</dd></div><div><dt>Added</dt><dd>${escapeHtml(transaction.created_at||"—")}</dd></div></dl>`;
    $("transactionDetailsTitle").textContent=transaction.title;
    $("transactionDetailsModal").classList.remove("hidden");
  }catch(error){toast(error.message)}
}
function closeTransactionDetails(){$("transactionDetailsModal").classList.add("hidden")}
function editDetailedTransaction(){const transaction=selectedDetailTransaction;closeTransactionDetails();if(transaction)openTransactionForm(transaction)}

function renderBudgetPlanning(){
  const budget=financeData.budget;
  $("monthlyBudgetAmount").value=budget.budget_cents?String((budget.budget_cents/100).toFixed(2)):"";
  $("monthlyBudgetSummary").innerHTML=budget.budget_cents?`<div class="utilization-heading"><span>${formatMoney(budget.spent_cents)} spent</span><strong>${budget.percent}%</strong></div><div class="category-track"><span class="${budget.percent>=100?"over-budget":budget.percent>=90?"near-budget":""}" style="width:${Math.min(100,budget.percent)}%"></span></div><p>${formatMoney(budget.remaining_cents)} remaining for ${escapeHtml(state.month)}</p>`:'<p class="budget-empty">No monthly limit set for this period.</p>';
  $("categoryBudgetPeriod").textContent=monthNames[Number(state.month.slice(5))-1]+" "+state.month.slice(0,4);
  $("categoryBudgetList").innerHTML=budget.categories.length?budget.categories.map(item=>`<div class="category-budget-row"><div class="category-budget-main"><div><strong>${escapeHtml(item.category)}</strong><small>${formatMoney(item.spent_cents)} of ${formatMoney(item.budget_cents)}</small></div><div class="category-budget-numbers"><b>${formatMoney(item.remaining_cents)}</b><span>${item.percent}% used</span></div></div><div class="category-track"><span class="${item.percent>=100?"over-budget":item.percent>=90?"near-budget":""}" style="width:${Math.min(100,item.percent)}%"></span></div><button type="button" class="delete-btn" aria-label="Delete ${escapeHtml(item.category)} budget" onclick="deleteCategoryBudget(${item.id})">×</button></div>`).join(""):'<p class="budget-empty">No category limits yet. Add one above to track spending against a target.</p>';
}

async function saveMonthlyBudget(event){
  event.preventDefault();
  try{await api("/api/finance/budget","PUT",{month:state.month,amount:$("monthlyBudgetAmount").value});await loadFinanceData();toast("Monthly budget saved.")}catch(error){toast(error.message)}
}
async function saveCategoryBudget(event){
  event.preventDefault();
  try{await api("/api/finance/category-budgets","POST",{month:state.month,category:$("categoryBudgetName").value,amount:$("categoryBudgetAmount").value});$("categoryBudgetForm").reset();await loadFinanceData();toast("Category budget saved.")}catch(error){toast(error.message)}
}
async function deleteCategoryBudget(id){
  if(!confirm("Delete this category budget?"))return;
  try{await api(`/api/finance/category-budgets/${id}`,"DELETE");await loadFinanceData();toast("Category budget deleted.")}catch(error){toast(error.message)}
}

function renderSavings(){
  const goals=financeData.goals;
  $("savingsTotal").textContent=formatMoney(financeData.summary.savings_cents);
  $("activeGoalCount").textContent=goals.filter(goal=>goal.saved_cents<goal.target_cents).length;
  $("completedGoalCount").textContent=goals.filter(goal=>goal.saved_cents>=goal.target_cents).length;
  $("savingsGoalList").innerHTML=goals.length?goals.map(goal=>`<article class="card goal-card"><div class="goal-card-top"><div><span class="hero-label">SAVINGS GOAL</span><h3>${escapeHtml(goal.name)}</h3></div><button type="button" class="mini-action" aria-label="Edit ${escapeHtml(goal.name)}" onclick="openGoalForm(${goal.id})">✎</button></div><div class="goal-amounts"><strong>${formatMoney(goal.saved_cents)}</strong><span>of ${formatMoney(goal.target_cents)}</span></div><div class="category-track"><span style="width:${goal.percent}%"></span></div><div class="goal-footer"><span>${goal.percent}% complete</span><span>${goal.target_date?`Target ${formatDate(goal.target_date)}`:"No target date"}</span></div><div class="goal-actions"><button type="button" class="primary-btn compact-btn" onclick="openSavingsEntry(${goal.id},'contribution')">+ Contribute</button><button type="button" class="secondary-btn compact-btn" onclick="openSavingsEntry(${goal.id},'withdrawal')">Withdraw</button><button type="button" class="secondary-btn compact-btn" onclick="viewSavingsHistory(${goal.id})">History</button><button type="button" class="delete-btn" aria-label="Archive ${escapeHtml(goal.name)}" onclick="deleteSavingsGoal(${goal.id})">×</button></div></article>`).join(""):'<div class="empty-card"><span class="empty-orbit">₱</span><h3>No savings goals yet</h3><p>Create a goal and track each contribution as its own record.</p><button class="primary-btn" type="button" onclick="openGoalForm()">Create a savings goal</button></div>';
}

function openGoalForm(id=null){
  const goal=id?financeData.goals.find(item=>item.id===id):null;
  editingGoalId=goal?goal.id:null;
  $("goalModalTitle").textContent=goal?"Edit savings goal":"New savings goal";
  $("goalName").value=goal?.name||"";
  $("goalTarget").value=goal?String((goal.target_cents/100).toFixed(2)):"";
  $("goalDate").value=goal?.target_date||"";
  $("goalModal").classList.remove("hidden");
  $("goalName").focus();
}
function closeGoalForm(){$("goalModal").classList.add("hidden")}
async function saveGoal(event){
  event.preventDefault();
  const payload={name:$("goalName").value,target_amount:$("goalTarget").value,target_date:$("goalDate").value||null};
  try{
    if(editingGoalId)await api(`/api/finance/savings/goals/${editingGoalId}`,"PATCH",payload);
    else await api("/api/finance/savings/goals","POST",payload);
    closeGoalForm();await loadFinanceData();toast("Savings goal saved.");editingGoalId=null;
  }catch(error){toast(error.message)}
}
function openSavingsEntry(goalId,kind){
  const goal=financeData.goals.find(item=>item.id===goalId);
  if(!goal)return;
  selectedSavingsGoalId=goalId;
  $("savingsEntryGoal").textContent=goal.name;
  $("savingsEntryKind").value=kind;
  $("savingsEntryAmount").value="";
  $("savingsEntryNotes").value="";
  populateTransactionChoices();
  $("savingsEntryDate").value=localDate();
  $("savingsEntryModal").classList.remove("hidden");
  $("savingsEntryAmount").focus();
}
function closeSavingsEntryForm(){$("savingsEntryModal").classList.add("hidden")}
async function saveSavingsEntry(event){
  event.preventDefault();
  try{
    await api(`/api/finance/savings/goals/${selectedSavingsGoalId}/entries`,"POST",{
      kind:$("savingsEntryKind").value,amount:$("savingsEntryAmount").value,
      entry_date:$("savingsEntryDate").value,wallet_id:$("savingsEntryWallet").value||null,
      notes:$("savingsEntryNotes").value
    });
    closeSavingsEntryForm();await loadFinanceData();toast("Savings activity recorded.");
  }catch(error){toast(error.message)}
}
async function deleteSavingsGoal(id){
  if(!confirm("Archive this savings goal? Its contribution history will be preserved."))return;
  try{await api(`/api/finance/savings/goals/${id}`,"DELETE");await loadFinanceData();toast("Savings goal archived.")}catch(error){toast(error.message)}
}
function closeSavingsHistory(){$("savingsHistory").classList.add("hidden")}
async function viewSavingsHistory(goalId){
  try{
    const goal=financeData.goals.find(item=>item.id===goalId);
    const entries=await api(`/api/finance/savings/goals/${goalId}/entries`);
    $("savingsHistoryTitle").textContent=`${goal?.name||"Savings"} history`;
    $("savingsHistoryList").innerHTML=entries.length?entries.map(entry=>`<div class="compact-history-row"><span><strong>${entry.kind==="contribution"?"Contribution":"Withdrawal"}</strong><small>${formatDate(entry.entry_date)} · ${escapeHtml(entry.notes||entry.wallet_name||"Savings activity")}</small></span><b class="${entry.kind}">${entry.kind==="contribution"?"+":"−"}${formatMoney(entry.amount_cents)}</b><button type="button" class="delete-btn" aria-label="Delete savings entry" onclick="deleteSavingsEntry(${entry.id},${goalId})">×</button></div>`).join(""):'<p class="budget-empty">No entries recorded yet.</p>';
    $("savingsHistory").classList.remove("hidden");
    $("savingsHistory").scrollIntoView({behavior:"smooth",block:"nearest"});
  }catch(error){toast(error.message)}
}
async function deleteSavingsEntry(entryId,goalId){
  if(!confirm("Delete this savings entry? The goal balance and linked wallet will be recalculated."))return;
  try{
    await api(`/api/finance/savings/entries/${entryId}`,"DELETE");
    await loadFinanceData();
    await viewSavingsHistory(goalId);
    toast("Savings entry deleted.");
  }catch(error){toast(error.message)}
}

function renderWallets(){
  const wallets=financeData.wallets;
  $("walletList").innerHTML=wallets.length?wallets.map(wallet=>`<article class="card wallet-card"><div class="wallet-card-top"><span class="wallet-symbol">◈</span><button type="button" class="mini-action" aria-label="Edit ${escapeHtml(wallet.name)}" onclick="openWalletForm(${wallet.id})">✎</button></div><span class="wallet-label">AVAILABLE BALANCE</span><strong class="wallet-balance">${formatMoney(wallet.balance_cents)}</strong><div class="wallet-card-footer"><span>${escapeHtml(wallet.name)}</span><span>Opening ${formatMoney(wallet.opening_balance_cents)}</span></div><button type="button" class="delete-btn wallet-delete" aria-label="Delete ${escapeHtml(wallet.name)}" onclick="deleteWallet(${wallet.id})">×</button></article>`).join(""):'<p class="budget-empty">Create a wallet to track account balances.</p>';
  populateTransactionChoices();
  $("transferDate").value=localDate();
  $("transferForm").querySelectorAll("button[type=submit]")[0].disabled=wallets.length<2;
  $("transferHistory").innerHTML=financeData.transfers.length?financeData.transfers.slice(0,8).map(item=>`<div class="compact-history-row"><span><strong>${escapeHtml(item.from_wallet)} → ${escapeHtml(item.to_wallet)}</strong><small>${formatDate(item.transfer_date)}</small></span><b>${formatMoney(item.amount_cents)}</b></div>`).join(""):'<p class="budget-empty">Wallet transfers will appear here.</p>';
}
function openWalletForm(id=null){
  const wallet=id?financeData.wallets.find(item=>item.id===id):null;
  editingWalletId=wallet?wallet.id:null;
  $("walletModalTitle").textContent=wallet?"Edit wallet":"Add wallet";
  $("walletName").value=wallet?.name||"";
  $("walletOpening").value=wallet?String((wallet.opening_balance_cents/100).toFixed(2)):"0.00";
  $("walletModal").classList.remove("hidden");
  $("walletName").focus();
}
function closeWalletForm(){$("walletModal").classList.add("hidden")}
async function saveWallet(event){
  event.preventDefault();
  const payload={name:$("walletName").value,opening_balance:$("walletOpening").value};
  try{
    if(editingWalletId)await api(`/api/finance/wallets/${editingWalletId}`,"PATCH",payload);
    else await api("/api/finance/wallets","POST",payload);
    closeWalletForm();await loadFinanceData();toast("Wallet saved.");editingWalletId=null;
  }catch(error){toast(error.message)}
}
async function deleteWallet(id){
  if(!confirm("Delete this wallet? Wallets with linked financial history cannot be deleted."))return;
  try{await api(`/api/finance/wallets/${id}`,"DELETE");await loadFinanceData();toast("Wallet deleted.")}catch(error){toast(error.message)}
}
async function transferFunds(event){
  event.preventDefault();
  try{
    await api("/api/finance/wallet-transfers","POST",{
      from_wallet_id:$("transferFrom").value,to_wallet_id:$("transferTo").value,
      amount:$("transferAmount").value,transfer_date:$("transferDate").value
    });
    $("transferForm").reset();await loadFinanceData();toast("Transfer recorded.");
  }catch(error){toast(error.message)}
}

function renderRecurring(){
  const rules=financeData.recurring;
  $("recurringList").innerHTML=rules.length?rules.map(rule=>`<article class="card recurring-row"><div class="recurring-kind ${rule.kind}">${rule.kind==="income"?"↗":"↘"}</div><div class="recurring-description"><strong>${escapeHtml(rule.title)}</strong><span>${escapeHtml(rule.category)} · ${escapeHtml(rule.frequency)} · ${escapeHtml(rule.payment_method)}</span><small>${rule.active?`Next date ${formatDate(rule.next_run_date)}`:"Paused"}${rule.end_date?` · Ends ${formatDate(rule.end_date)}`:""}</small></div><strong class="transaction-amount ${rule.kind}">${rule.kind==="income"?"+":"−"}${formatMoney(rule.amount_cents)}</strong><button type="button" class="mini-action" aria-label="Edit ${escapeHtml(rule.title)}" onclick="openRecurringForm(${rule.id})">✎</button><button type="button" class="secondary-btn compact-btn" onclick="toggleRecurring(${rule.id})">${rule.active?"Pause":"Resume"}</button><button type="button" class="delete-btn" aria-label="Stop ${escapeHtml(rule.title)}" onclick="stopRecurring(${rule.id})">×</button></article>`).join(""):'<div class="empty-card"><h3>No recurring items</h3><p>Add recurring income or bills. Due entries are generated once and listed in transaction history.</p><button class="primary-btn" type="button" onclick="openRecurringForm()">Create a schedule</button></div>';
}
function openRecurringForm(id=null){
  const rule=id?financeData.recurring.find(item=>item.id===id):null;
  editingRecurringId=rule?rule.id:null;
  $("recurringModalTitle").textContent=rule?"Edit recurring transaction":"Add recurring transaction";
  $("recurringKind").value=rule?.kind||"expense";
  $("recurringTitle").value=rule?.title||"";
  $("recurringCategory").value=rule?.category||"Bills and Utilities";
  $("recurringAmount").value=rule?String((rule.amount_cents/100).toFixed(2)):"";
  $("recurringFrequency").value=rule?.frequency||"monthly";
  $("recurringStart").value=rule?.start_date||localDate();
  $("recurringEnd").value=rule?.end_date||"";
  populateTransactionChoices();
  $("recurringPayment").value=rule?.payment_method||"Cash";
  $("recurringWallet").value=rule?.wallet_id||"";
  $("recurringModal").classList.remove("hidden");
  $("recurringTitle").focus();
}
function closeRecurringForm(){$("recurringModal").classList.add("hidden")}
async function saveRecurring(event){
  event.preventDefault();
  const payload={
    kind:$("recurringKind").value,title:$("recurringTitle").value,
    category:$("recurringCategory").value,amount:$("recurringAmount").value,
    payment_method:$("recurringPayment").value,wallet_id:$("recurringWallet").value||null,
    frequency:$("recurringFrequency").value,start_date:$("recurringStart").value,
    end_date:$("recurringEnd").value||null
  };
  try{
    if(editingRecurringId)await api(`/api/finance/recurring/${editingRecurringId}`,"PATCH",payload);
    else await api("/api/finance/recurring","POST",payload);
    closeRecurringForm();await loadData();toast("Recurring schedule saved.");editingRecurringId=null;
  }catch(error){toast(error.message)}
}
async function toggleRecurring(id){
  const rule=financeData.recurring.find(item=>item.id===id);
  if(!rule)return;
  try{await api(`/api/finance/recurring/${id}`,"PATCH",{active:rule.active?0:1});await loadFinanceData();toast(rule.active?"Recurring item paused.":"Recurring item resumed.")}catch(error){toast(error.message)}
}
async function stopRecurring(id){
  if(!confirm("Stop this recurring schedule? Generated transactions will remain in history."))return;
  try{await api(`/api/finance/recurring/${id}`,"DELETE");await loadFinanceData();toast("Recurring schedule stopped.")}catch(error){toast(error.message)}
}

function setReportRange(){
  const preset=$("reportPreset").value;
  const current=new Date();
  let start,end;
  if(preset==="daily")start=end=localDate();
  else if(preset==="weekly"){
    const monday=new Date(current);monday.setDate(current.getDate()-((current.getDay()+6)%7));
    const sunday=new Date(monday);sunday.setDate(monday.getDate()+6);
    start=localDate(monday);end=localDate(sunday);
  }else if(preset==="monthly"){({start,end}=selectedMonthRange())}
  else if(preset==="yearly"){const year=state.month.slice(0,4);start=`${year}-01-01`;end=`${year}-12-31`}
  if(start){$("reportStart").value=start;$("reportEnd").value=end}
}
async function runFinancialReport(event){
  if(event)event.preventDefault();
  try{
    const report=await api("/api/finance/reports","POST",{start:$("reportStart").value,end:$("reportEnd").value});
    renderFinancialReport(report);
  }catch(error){toast(error.message)}
}
function renderFinancialReport(report){
  const cards=[["Income",report.income_cents,"teal",true],["Expenses",report.expense_cents,"pink",true],["Net cash flow",report.net_cents,"yellow",true],["Transactions",report.transaction_count,"purple",false]];
  $("reportSummary").innerHTML=cards.map(([label,value,color,isMoney])=>`<article class="stat-card accent-${color}"><span>${label}</span><strong>${isMoney?formatMoney(value):value}</strong></article>`).join("");
  drawCategoryChart("reportCategoryChart",report.categories);
  drawDailyReportChart(report.daily);
  $("reportMonthlyList").innerHTML=report.monthly.length?report.monthly.map(item=>`<div class="report-month-row"><strong>${monthNames[Number(item.month.slice(5))-1]} ${item.month.slice(0,4)}</strong><span>Income ${formatMoney(item.income_cents)}</span><span>Expenses ${formatMoney(item.expense_cents)}</span><b>Net ${formatMoney(item.income_cents-item.expense_cents)}</b></div>`).join(""):'<p class="budget-empty">No financial activity in this range.</p>';
}
function drawDailyReportChart(rows){
  const {context:ctx,width:w,height:h}=setupFinanceCanvas("reportFlowChart",220);
  if(!rows.length){ctx.fillStyle="#8290a8";ctx.fillText("No activity in this date range.",18,42);return}
  const shown=rows.slice(-20),max=Math.max(1,...shown.flatMap(row=>[row.income_cents,row.expense_cents]));
  const left=30,top=15,bottom=29,plotW=w-left-12,plotH=h-top-bottom,group=plotW/shown.length,bar=Math.min(15,group*.32);
  shown.forEach((row,index)=>{
    const x=left+group*index+group/2;
    const incomeHeight=row.income_cents/max*plotH,expenseHeight=row.expense_cents/max*plotH;
    ctx.fillStyle="#35f0d0";ctx.fillRect(x-bar-1,top+plotH-incomeHeight,bar,incomeHeight);
    ctx.fillStyle="#f45bce";ctx.fillRect(x+1,top+plotH-expenseHeight,bar,expenseHeight);
    if(index%Math.max(1,Math.ceil(shown.length/8))===0){ctx.fillStyle="#8290a8";ctx.fillText(Number(row.day.slice(8)),x-5,h-8)}
  });
}
function exportReport(type){
  const params=new URLSearchParams({type,start:$("reportStart").value,end:$("reportEnd").value});
  window.location.href="/api/finance/export?"+params.toString();
}
function printReport(){window.print()}

let selectedCalendarDate=null;
function renderCalendar(){
  const month=state.month;
  if(!month||!$("financialCalendar"))return;
  const [year,monthNumber]=month.split("-").map(Number);
  $("calendarMonthTitle").textContent=`${monthNames[monthNumber-1]} ${year}`;
  const days=new Date(year,monthNumber,0).getDate();
  const offset=(new Date(year,monthNumber-1,1).getDay()+6)%7;
  const eventsByDate={};
  financeData.calendar.forEach(event=>(eventsByDate[event.date]||(eventsByDate[event.date]=[])).push(event));
  if(!selectedCalendarDate||selectedCalendarDate.slice(0,7)!==month)selectedCalendarDate=`${month}-01`;
  let cells="";
  for(let i=0;i<offset;i++)cells+='<div class="calendar-cell calendar-blank" aria-hidden="true"></div>';
  for(let day=1;day<=days;day++){
    const key=`${month}-${String(day).padStart(2,"0")}`,events=eventsByDate[key]||[];
    const kinds=[...new Set(events.map(event=>event.event_type))];
    cells+=`<button type="button" class="calendar-cell ${selectedCalendarDate===key?"selected":""}" onclick="selectCalendarDay('${key}')"><span>${day}</span><div class="calendar-dots">${kinds.slice(0,4).map(kind=>`<i class="dot-${kind}"></i>`).join("")}</div><small>${events.length||""}</small></button>`;
  }
  $("financialCalendar").innerHTML=cells;
  renderCalendarDay(eventsByDate[selectedCalendarDate]||[]);
}
function selectCalendarDay(day){
  selectedCalendarDate=day;
  renderCalendar();
}
function renderCalendarDay(events){
  $("calendarSelectedTitle").textContent=selectedCalendarDate?formatDate(selectedCalendarDate):"Select a day";
  $("calendarDayEvents").innerHTML=events.length?events.map(event=>`<div class="compact-history-row"><span><strong>${escapeHtml(event.title)}</strong><small>${escapeHtml(event.category||event.event_type)} · ${escapeHtml(event.event_type)}</small></span><b class="${event.event_type}">${event.amount_cents===undefined?"":formatMoney(event.amount_cents)}</b></div>`).join(""):'<p class="budget-empty">No financial activity on this date.</p>';
}

function renderNotifications(){
  const notifications=financeData.notifications;
  const unread=notifications.filter(item=>!item.read_at).length;
  $("unreadBadge").textContent=unread;
  $("unreadBadge").classList.toggle("hidden",unread===0);
  $("notificationList").innerHTML=notifications.length?notifications.map(item=>`<article class="card notification-item ${item.read_at?"read":""}"><span class="notification-mark">${escapeHtml(item.kind)}</span><div><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.message)}</p><small>${escapeHtml(item.created_at)}</small></div>${item.read_at?"":`<button type="button" class="secondary-btn compact-btn" onclick="markNotificationRead(${item.id})">Mark read</button>`}</article>`).join(""):'<div class="empty-card"><h3>You’re all caught up</h3><p>Budget and savings alerts will show here when they need your attention.</p></div>';
}
async function markNotificationRead(id){
  try{await api(`/api/finance/notifications/${id}/read`,"POST",{});await loadFinanceData()}catch(error){toast(error.message)}
}
async function markAllNotificationsRead(){
  try{await api("/api/finance/notifications/read-all","POST",{});await loadFinanceData();toast("Notifications marked as read.")}catch(error){toast(error.message)}
}

const financePanels={
  overview:"financeOverview",transactions:"financeTransactionsPanel",planning:"financePlanningPanel",
  savings:"financeSavingsPanel",wallets:"financeWalletsPanel",recurring:"financeRecurringPanel",
  reports:"financeReportsPanel",calendar:"financeCalendarPanel",notifications:"financeNotificationsPanel"
};
function showFinancePanel(name){
  activeFinancePanel=name;
  document.querySelectorAll(".finance-tab").forEach(button=>button.classList.toggle("active",button.dataset.financeView===name));
  Object.entries(financePanels).forEach(([key,id])=>$(id).classList.toggle("hidden",key!==name));
  if(name==="transactions")filterFinanceTransactions();
  if(name==="calendar")renderCalendar();
  if(name==="reports"){if(!$("reportStart").value||$("reportPreset").value!=="custom")setReportRange();runFinancialReport()}
}
function openTaskForm(taskId=null,dueDate=null){
  editingTaskId=taskId;
  const task=[...(state.tasks||[]),...(state.archived_tasks||[])].find(item=>item.id===taskId);
  $("taskForm").reset();
  $("taskModalTitle").textContent=task?"Task details":"Add a task";
  $("taskModalSubtitle").textContent=task?"Review and update this objective.":"Define the next objective.";
  $("taskDateMetadata").textContent=task?`Created ${task.created_at?new Date(task.created_at).toLocaleString():"—"} · Updated ${task.updated_at?new Date(task.updated_at).toLocaleString():"—"}${task.completed_at?` · Completed ${new Date(task.completed_at).toLocaleString()}`:""}`:"";
  $("taskSaveButton").textContent=task?"Save changes":"Add task";
  $("taskName").value=task?.title||"";
  $("taskDescription").value=task?.description||"";
  $("taskCategory").value=task?.category||"Personal";
  $("taskPriority").value=task?.priority||"Medium";
  $("taskStatus").value=task?.status||"Not Started";
  $("taskStartDate").value=task?.start_date||"";
  $("taskDate").value=task?.due_date||dueDate||"";
  $("taskTags").value=(task?.tags||[]).join(", ");
  $("taskNotes").value=task?.notes||"";
  $("taskRecurrenceType").value=task?.recurrence?.recurrence_type||"";
  $("taskRecurrenceInterval").value=task?.recurrence?.interval||1;
  $("taskRecurrenceUnit").value=task?.recurrence?.unit||"day";
  $("taskRecurrenceStart").value=task?.recurrence?.start_date||"";
  $("taskRecurrenceEnd").value=task?.recurrence?.end_date||"";
  $("taskRecurrenceActive").checked=task?.recurrence?!!task.recurrence.active:true;
  $("taskReminderEnabled").checked=!!task?.reminder_enabled;
  $("taskReminderDate").value=task?.reminder_date||"";
  $("taskReminderTime").value=task?.reminder_time||"";
  $("taskReminderMessage").value=task?.reminder_message||"";
  $("taskRelatedTracker").value=task?.related_tracker||"";
  updateTaskRelationshipControls(task?.related_id||"");
  $("taskActivityList").innerHTML=task?'<p class="task-meta">Loading task activity...</p>':'<p class="task-meta">Save the task before adding checklist items or activity.</p>';
  $("taskSubtaskProgress").textContent=task?`${task.subtask_completed||0}/${task.subtask_total||0}`:"0/0";
  $("taskSubtaskEditor").innerHTML=task?'<p class="task-meta">Loading checklist...</p>':'<p class="task-meta">Save the objective first, then add checklist items here.</p>';
  updateTaskRecurrenceControls();
  $("taskModal").classList.remove("hidden");
  $("taskName").focus();
  if(task)loadTaskModalDetails(task.id).catch(error=>toast(error.message));
}
function closeTaskForm(){$("taskModal").classList.add("hidden")}
function updateTaskRelationshipControls(selectedId=""){
  const tracker=$("taskRelatedTracker").value;
  const hasTracker=Boolean(tracker);
  const records=state.task_related_records?.[tracker]||[];
  $("taskRelatedId").innerHTML=hasTracker
    ?'<option value="">Choose a record</option>'+records.map(item=>`<option value="${item.id}">${escapeHtml(item.name)}</option>`).join("")
    :'<option value="">Choose a tracker first</option>';
  $("taskRelatedId").disabled=!hasTracker;
  $("taskRelatedId").required=hasTracker;
  $("taskRelatedId").value=selectedId?String(selectedId):"";
}
function updateTaskRecurrenceControls(){
  const selected=$("taskRecurrenceType").value;
  $("taskRecurrenceIntervalWrap").classList.toggle("hidden",!selected);
  $("taskRecurrenceUnitWrap").classList.toggle("hidden",selected!=="custom");
}
async function loadTaskModalDetails(taskId){
  const details=await api(`/api/tasks/${taskId}`);
  const recurrenceHistory=await api(`/api/tasks/${taskId}/recurrence`);
  const subtasks=details.subtasks||[];
  $("taskSubtaskProgress").textContent=`${details.subtask_completed||0}/${details.subtask_total||0}`;
  $("taskSubtaskEditor").innerHTML=`<div class="task-subtask-add"><input id="taskNewSubtask" type="text" maxlength="160" placeholder="Add a checklist item"><button type="button" class="secondary-btn" onclick="addTaskSubtask()">Add</button></div>${subtasks.length?subtasks.map(item=>`<div class="task-subtask-row"><input type="checkbox" aria-label="Complete ${escapeHtml(item.title)}" ${item.is_completed?"checked":""} onchange="toggleTaskSubtask(${item.id},this.checked)"><input data-subtask-input="${item.id}" type="text" maxlength="160" value="${escapeHtml(item.title)}" aria-label="Edit checklist item"><button type="button" class="task-action-btn" aria-label="Save checklist item" onclick="updateTaskSubtask(${item.id})">✓</button><button type="button" class="task-action-btn task-delete-action" aria-label="Delete checklist item" onclick="deleteTaskSubtask(${item.id})">×</button></div>`).join(""):'<p class="task-empty-note">No checklist items yet.</p>'}`;
  $("taskActivityList").innerHTML=details.activity?.length?details.activity.map(item=>`<div class="task-activity-row"><span>${escapeHtml(item.event)}</span><small>${escapeHtml(item.details||"")} ${item.created_at?`· ${new Date(item.created_at).toLocaleString()}`:""}</small></div>`).join(""):'<p class="task-empty-note">No activity recorded yet.</p>';
  $("taskRecurrenceHistory").innerHTML=recurrenceHistory.instances?.length?`<div class="task-recurrence-instance-list">${recurrenceHistory.instances.map(item=>`<div class="task-recurrence-instance"><span>${formatDate(item.occurrence_date)}</span><strong>${escapeHtml(item.status)}</strong><small>${escapeHtml(item.title)}</small></div>`).join("")}</div>`:'<p class="task-empty-note">No recurring instances recorded yet.</p>';
}
async function saveTask(event){
  event.preventDefault();
  if(savingTask)return;
  savingTask=true;$("taskSaveButton").disabled=true;$("taskSaveButton").textContent="Saving...";
  const recurrenceType=$("taskRecurrenceType").value;
  const payload={
    title:$("taskName").value,description:$("taskDescription").value,category:$("taskCategory").value,
    priority:$("taskPriority").value,status:$("taskStatus").value,start_date:$("taskStartDate").value||null,
    due_date:$("taskDate").value||null,tags:$("taskTags").value,notes:$("taskNotes").value,
    reminder_enabled:$("taskReminderEnabled").checked,reminder_date:$("taskReminderDate").value||null,
    reminder_time:$("taskReminderTime").value,reminder_message:$("taskReminderMessage").value,
    related_tracker:$("taskRelatedTracker").value,
    related_id:$("taskRelatedTracker").value&&$("taskRelatedId").value
      ?Number($("taskRelatedId").value):null
  };
  if(editingTaskId||recurrenceType)payload.recurrence=recurrenceType?{
    type:recurrenceType,interval:Number($("taskRecurrenceInterval").value),
    unit:$("taskRecurrenceUnit").value,start_date:$("taskRecurrenceStart").value||null,
    end_date:$("taskRecurrenceEnd").value||null,active:$("taskRecurrenceActive").checked
  }:null;
  try{
    if(editingTaskId)await api(`/api/tasks/${editingTaskId}`,"PATCH",payload);
    else await api("/api/tasks","POST",payload);
    closeTaskForm();await loadData();toast(editingTaskId?"Task updated.":"Task created.");
  }catch(error){toast(error.message)}
  finally{savingTask=false;$("taskSaveButton").disabled=false;$("taskSaveButton").textContent=editingTaskId?"Save changes":"Add task"}
}
async function changeStatus(id,status){
  try{await api(`/api/tasks/${id}`,"PATCH",{status});await loadData();toast(status==="Completed"?"Objective completed.":"Task status updated.")}
  catch(error){toast(error.message)}
}
async function duplicateTask(id){
  try{await api(`/api/tasks/${id}/duplicate`,"POST",{});await loadData();toast("Task duplicated.")}
  catch(error){toast(error.message)}
}
async function archiveTask(id){
  const task=state.tasks.find(item=>item.id===id);
  if(!task||!confirm(`Archive “${task.title}”? It can be restored later.`))return;
  try{await api(`/api/tasks/${id}/archive`,"POST",{});await loadData();toast("Task archived.")}
  catch(error){toast(error.message)}
}
async function restoreTask(id){
  try{await api(`/api/tasks/${id}/restore`,"POST",{});await loadData();showArchivedTasks=true;renderTasks();toast("Task restored.")}
  catch(error){toast(error.message)}
}
async function removeTask(id){
  const task=[...(state.tasks||[]),...(state.archived_tasks||[])].find(item=>item.id===id);
  if(!task||!confirm(`Permanently delete “${task.title}” and its checklist and activity history?`))return;
  try{await api(`/api/tasks/${id}`,"DELETE");await loadData();toast("Task deleted.")}
  catch(error){toast(error.message)}
}
async function addTaskSubtask(){
  if(!editingTaskId)return;
  const input=$("taskNewSubtask"),title=input.value.trim();if(!title){input.focus();return}
  try{await api(`/api/tasks/${editingTaskId}/subtasks`,"POST",{title});await loadData();await loadTaskModalDetails(editingTaskId)}
  catch(error){toast(error.message)}
}
async function toggleTaskSubtask(id,isCompleted){
  try{await api(`/api/tasks/${editingTaskId}/subtasks/${id}`,"PATCH",{is_completed:isCompleted});await loadData();await loadTaskModalDetails(editingTaskId)}
  catch(error){toast(error.message)}
}
async function updateTaskSubtask(id){
  const input=document.querySelector(`[data-subtask-input="${id}"]`);
  try{await api(`/api/tasks/${editingTaskId}/subtasks/${id}`,"PATCH",{title:input.value});await loadData();await loadTaskModalDetails(editingTaskId);toast("Checklist item updated.")}
  catch(error){toast(error.message)}
}
async function deleteTaskSubtask(id){
  try{await api(`/api/tasks/${editingTaskId}/subtasks/${id}`,"DELETE");await loadData();await loadTaskModalDetails(editingTaskId)}
  catch(error){toast(error.message)}
}
async function requestTaskNotificationPermission(){
  if(typeof Notification==="undefined"){toast("This browser does not support notifications. In-app reminders remain available.");return}
  if(Notification.permission==="denied"){toast("Notifications are blocked in browser settings. In-app reminders remain available.");return}
  try{const permission=await Notification.requestPermission();toast(permission==="granted"?"Task notifications enabled.":"Permission not granted; in-app reminders remain available.")}
  catch(error){toast("Could not request notification permission. In-app reminders remain available.")}
}
function renderTaskReminders(){
  if(!state.tasks?.length)return;
  const today=localDate(),now=new Date(),currentTime=`${String(now.getHours()).padStart(2,"0")}:${String(now.getMinutes()).padStart(2,"0")}`;
  const dueReminders=state.tasks.filter(task=>task.reminder_enabled&&task.reminder_date&&task.reminder_date<=today&&(!task.reminder_time||task.reminder_date<today||task.reminder_time<=currentTime)&&task.status!=="Completed"&&task.status!=="Cancelled").filter(task=>{
    const key=`task-reminder-${task.id}-${task.reminder_date}-${task.reminder_time||"any"}`;
    if(sentTaskNotices.has(key))return false;
    try{if(localStorage.getItem(key))return false}catch(error){console.warn("Could not read the task reminder state.",error)}
    sentTaskNotices.add(key);try{localStorage.setItem(key,"1")}catch(error){console.warn("Could not save the task reminder state.",error)}
    return true;
  });
  const overdue=(state.tasks||[]).filter(task=>task.due_date&&task.due_date<today&&!["Completed","Cancelled"].includes(task.status));
  const todayTasks=(state.tasks||[]).filter(task=>task.due_date===today&&!["Completed","Cancelled"].includes(task.status));
  const upcoming=(state.tasks||[]).filter(task=>task.due_date>today&&task.due_date<=localDate(new Date(now.getFullYear(),now.getMonth(),now.getDate()+7))&&!["Completed","Cancelled"].includes(task.status));
  const urgent=(state.tasks||[]).filter(task=>task.priority==="Urgent"&&!["Completed","Cancelled"].includes(task.status));
  const digestKey=`task-digest-${today}`;
  let digestSent=sentTaskNotices.has(digestKey);
  try{digestSent=digestSent||localStorage.getItem(digestKey)==="1"}catch(error){console.warn("Could not read the task notice state.",error)}
  let digest="";
  if(!digestSent&&(overdue.length||todayTasks.length||upcoming.length||urgent.length)){
    digest=[overdue.length?`${overdue.length} overdue`:"",todayTasks.length?`${todayTasks.length} due today`:"",upcoming.length?`${upcoming.length} upcoming`:"",urgent.length?`${urgent.length} urgent`:""].filter(Boolean).join(" · ");
    sentTaskNotices.add(digestKey);try{localStorage.setItem(digestKey,"1")}catch(error){console.warn("Could not save the task notice state.",error)}
  }
  if(typeof Notification!=="undefined"&&Notification.permission==="granted"){
    try{
      dueReminders.forEach(task=>new Notification(task.title,{body:task.reminder_message||"Your task reminder is due."}));
      if(digest)new Notification("Quiet Progress · Task briefing",{body:digest});
    }catch(error){console.error("Could not display task notifications.",error);toast("Could not display browser notifications. Check browser settings for details.")}
  }else if(dueReminders.length||digest){
    toast(dueReminders.length?`${dueReminders.length} task reminder${dueReminders.length===1?"":"s"} due${digest?` · ${digest}`:""}`:digest);
  }
}
function openBackupModal(){
  $("backupRestoreStatus").textContent="";
  $("backupModal").classList.remove("hidden");
}
function closeBackupModal(){$("backupModal").classList.add("hidden")}
async function restoreDatabase(event){
  event.preventDefault();
  const file=$("restoreDatabaseFile").files[0];
  if(!file){toast("Choose a database backup file.");return}
  if(!confirm("Restore this backup? It will replace all current habits, tasks, budgets, and finance history."))return;
  const button=$("restoreDatabaseButton");
  button.disabled=true;button.textContent="Validating backup...";
  $("backupRestoreStatus").textContent="Checking the backup and preparing a safe restore...";
  try{
    const headers={},csrf=document.querySelector('meta[name="csrf-token"]')?.content;
    if(csrf)headers["X-CSRF-Token"]=csrf;
    const response=await fetch("/api/restore",{method:"POST",headers,body:new FormData($("restoreDatabaseForm"))});
    const result=await response.json();
    if(!response.ok)throw Error(result.error||"Restore failed.");
    $("backupRestoreStatus").textContent="Restore complete. Reloading your progress...";
    setTimeout(()=>window.location.reload(),500);
  }catch(error){
    $("backupRestoreStatus").textContent=error.message;
    toast(error.message);
  }finally{
    button.disabled=false;button.textContent="Restore database";
  }
}
function shiftMonth(delta){let d=new Date(state.month+"-01T12:00:00");d.setMonth(d.getMonth()+delta);$("monthPicker").value=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}`;loadData().catch(error=>toast(error.message))}

function showTrackerView(view){
  const views={habits:"Habit Tracker",tasks:"Task Tracker",budget:"Budget Tracker"};
  if(!Object.prototype.hasOwnProperty.call(views,view))return;
  document.querySelectorAll(".nav").forEach(button=>{
    const active=button.dataset.view===view;
    button.classList.toggle("active",active);
    button.setAttribute("aria-pressed",String(active));
  });
  $("mobileTrackerSelect").value=view;
  $("habitView").classList.toggle("hidden",view!=="habits");
  $("taskView").classList.toggle("hidden",view!=="tasks");
  $("budgetView").classList.toggle("hidden",view!=="budget");
  $("pageTitle").textContent=views[view];
  if(view==="habits"&&state.habit_analytics)renderHabits();
  if(view==="tasks"&&state.task_analytics)renderTasks();
  if(view==="budget")loadFinanceData().catch(error=>toast(error.message));
}

document.querySelectorAll(".nav").forEach(button=>button.addEventListener("click",()=>showTrackerView(button.dataset.view)));
$("mobileTrackerSelect").addEventListener("change",event=>showTrackerView(event.target.value));

document.querySelectorAll(".finance-tab").forEach(button=>button.addEventListener("click",()=>showFinancePanel(button.dataset.financeView)));
$("monthlyBudgetForm").addEventListener("submit",saveMonthlyBudget);
$("categoryBudgetForm").addEventListener("submit",saveCategoryBudget);
$("transferForm").addEventListener("submit",transferFunds);
$("reportForm").addEventListener("submit",runFinancialReport);
$("habitScheduleType").addEventListener("change",updateScheduleControls);
$("habitRelatedTracker").addEventListener("change",()=>updateHabitRelationshipControls());
$("habitSearch").addEventListener("input",renderHabitCards);
["habitCategoryFilter","habitSort"].forEach(id=>$(id).addEventListener("change",renderHabitCards));
$("milestoneType").addEventListener("change",updateMilestoneTarget);
$("taskForm").addEventListener("submit",saveTask);
$("taskRelatedTracker").addEventListener("change",()=>updateTaskRelationshipControls());
$("taskRecurrenceType").addEventListener("change",updateTaskRecurrenceControls);
["taskStatusFilter","taskPriorityFilter","taskCategoryFilter","taskDueFilter","taskSort"].forEach(id=>$(id).addEventListener("change",renderTasks));
$("taskSearch").addEventListener("input",renderTasks);
$("monthPicker").value=localDate().slice(0,7);
$("monthPicker").addEventListener("change",()=>loadData().catch(error=>toast(error.message)));
loadData().then(()=>{
  if(!habitReminderTimer)habitReminderTimer=setInterval(renderHabitReminders,60_000);
  if(!taskReminderTimer)taskReminderTimer=setInterval(renderTaskReminders,60_000);
  renderTaskReminders();
}).catch(error=>toast(error.message));
window.addEventListener("resize",()=>{
  if(state.habit_analytics&&!$("habitView").classList.contains("hidden"))renderHabitAnalytics();
  if(state.task_analytics&&!$("taskView").classList.contains("hidden"))renderTaskAnalytics();
  if(financeData.summary&&!$("budgetView").classList.contains("hidden"))renderBudget();
});
document.addEventListener("keydown",event=>{
  if(event.key==="Escape")document.querySelectorAll(".modal:not(.hidden)").forEach(modal=>modal.classList.add("hidden"));
});
