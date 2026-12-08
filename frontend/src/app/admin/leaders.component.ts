import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { AdminApiService } from '../core/admin-api.service';
import { errorMessage } from '../core/format';
import { LeaderAdmin } from '../core/models';

@Component({
  selector: 'app-admin-leaders',
  imports: [ReactiveFormsModule],
  template: `
    <div class="cta" style="margin-bottom:8px"><h1 style="margin:0">Leadership</h1>
      <button class="btn ink sm" type="button" (click)="edit(null)">Add profile</button></div>
    <p class="note" style="margin-bottom:18px">Profiles stay hidden on the About page until they are marked Published. Only publish verified information.</p>
    @if (error()) { <p class="err" role="alert">{{ error() }}</p> }
    <div class="scroll"><table class="stack">
      <thead><tr><th>Name</th><th>Role</th><th>Order</th><th>Status</th><th></th></tr></thead>
      <tbody>
        @for (l of items(); track l.id) {
          <tr><td data-l="Name">{{ l.name }}</td><td data-l="Role">{{ l.role }}</td><td data-l="Order">{{ l.sort }}</td>
            <td data-l="Status"><span class="pill" [class.pub]="l.published">{{ l.published ? 'Published' : 'Hidden' }}</span></td>
            <td data-l=""><button class="btn line sm" type="button" (click)="edit(l)">Edit</button></td></tr>
        } @empty { <tr><td colspan="5" class="soft">No profiles yet.</td></tr> }
      </tbody>
    </table></div>

    @if (editing()) {
      <form class="form" style="margin-top:24px" [formGroup]="form" (ngSubmit)="save()">
        <h2 style="font-size:24px;font-weight:600">{{ editingId() ? 'Edit profile' : 'New profile' }}</h2>
        <div class="row2">
          <div><label for="l-name">Name</label><input id="l-name" formControlName="name" maxlength="120"></div>
          <div><label for="l-role">Role</label><input id="l-role" formControlName="role" maxlength="120"></div>
        </div>
        <div><label for="l-bio">Biography</label><textarea id="l-bio" formControlName="bio" maxlength="5000"></textarea></div>
        <div class="row2">
          <div><label for="l-photo">Photo URL (https, optional)</label><input id="l-photo" formControlName="photo_url" maxlength="500"></div>
          <div><label for="l-sort">Display order</label><input id="l-sort" type="number" formControlName="sort"></div>
        </div>
        <label class="chk" for="l-pub"><input id="l-pub" type="checkbox" formControlName="published"><span>Published on the About page</span></label>
        <div class="toolbar">
          <button class="btn ink" type="submit" [disabled]="form.invalid">Save</button>
          @if (editingId()) { <button class="btn danger" type="button" (click)="remove()">Delete</button> }
          <button class="btn line" type="button" (click)="editing.set(false)">Cancel</button>
        </div>
      </form>
    }`,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LeadersComponent {
  private api = inject(AdminApiService);
  items = signal<LeaderAdmin[]>([]);
  editing = signal(false);
  editingId = signal<number | null>(null);
  error = signal('');
  form = inject(FormBuilder).nonNullable.group({
    name: ['', [Validators.required, Validators.minLength(2)]],
    role: ['', [Validators.required, Validators.minLength(2)]],
    bio: [''],
    photo_url: ['', Validators.pattern(/^(https:\/\/.+)?$/)],
    sort: [0],
    published: [false],
  });

  constructor() { this.load(); }

  load() {
    this.api.leaders().subscribe({ next: r => this.items.set(r), error: e => this.error.set(errorMessage(e)) });
  }

  edit(l: LeaderAdmin | null) {
    this.editingId.set(l?.id ?? null);
    this.form.setValue({
      name: l?.name ?? '', role: l?.role ?? '', bio: l?.bio ?? '', photo_url: l?.photo_url ?? '',
      sort: l?.sort ?? this.items().length, published: l?.published ?? false,
    });
    this.editing.set(true);
  }

  save() {
    const v = this.form.getRawValue();
    const body = { ...v, photo_url: v.photo_url.trim() || null };
    const id = this.editingId();
    (id ? this.api.updateLeader(id, body) : this.api.createLeader(body)).subscribe({
      next: () => { this.editing.set(false); this.load(); },
      error: e => this.error.set(errorMessage(e, 'Could not save the profile.')),
    });
  }

  remove() {
    const id = this.editingId();
    if (!id || !confirm('Delete this profile? This cannot be undone.')) return;
    this.api.deleteLeader(id).subscribe({
      next: () => { this.editing.set(false); this.load(); },
      error: e => this.error.set(errorMessage(e)),
    });
  }
}
