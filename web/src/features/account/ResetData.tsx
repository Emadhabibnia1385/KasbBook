import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import {
	Button,
	ErrorState,
	FormRoot,
	Modal,
	Notice,
	PageSkeleton,
	SubmitButton,
	TextField,
	toast,
} from "@nyxon/nasim";
import { useAuthResetAccount, useAuthResetPreview } from "@/api/generated/auth/auth";
import type { ResetPreviewResponse, UserResponse } from "@/api/generated/model";
import { reportFailure } from "@/shared/mutations";
import { t } from "@/strings";

function Group({ title, lines }: { title: string; lines: string[] }) {
	if (!lines.length) return null;
	return (
		<div className="flex flex-col gap-1">
			<p className="text-sm font-medium">{title}</p>
			<ul className="list-disc ps-5 text-sm text-muted">
				{lines.map((line, index) => (
					// Two books may carry the same name, and the list never reorders.
					<li key={`${index}-${line}`}>{line}</li>
				))}
			</ul>
		</div>
	);
}

function Confirm({
	preview,
	hasPassword,
	onDone,
}: {
	preview: ResetPreviewResponse;
	hasPassword: boolean;
	onDone: () => void;
}) {
	const queryClient = useQueryClient();
	const reset = useAuthResetAccount();
	const schema = z.object({
		word: z
			.string()
			.trim()
			.refine((value) => value === t.acct.resetWord, { error: t.acct.resetNeedWord }),
		password: hasPassword ? z.string().min(1, { error: t.acct.resetNeedPassword }) : z.string(),
	});
	const form = useForm<z.input<typeof schema>>({
		resolver: zodResolver(schema),
		defaultValues: { word: "", password: "" },
	});
	return (
		<FormRoot
			form={form}
			className="flex flex-col gap-4"
			onSubmit={async (values) => {
				try {
					await reset.mutateAsync({ data: { password: hasPassword ? values.password : null } });
				} catch (error) {
					reportFailure(error);
					return;
				}
				toast.success(t.acct.resetDone);
				onDone();
				// Every figure on every screen belonged to a book that is gone.
				await queryClient.resetQueries();
			}}
		>
			<Group title={t.acct.resetDeletes} lines={preview.books_to_delete} />
			<Group
				title={t.acct.resetPassesOn}
				lines={preview.books_to_pass_on.map(
					(book) => `${book.name} (${t.acct.resetNewOwner} ${book.to})`,
				)}
			/>
			<Group title={t.acct.resetLeaves} lines={preview.books_to_leave} />
			{preview.books_to_pass_on.length || preview.books_to_leave.length ? (
				<p className="text-sm text-muted">{t.acct.resetShared}</p>
			) : null}
			<Notice tone="warning">{t.acct.resetForever}</Notice>
			<TextField name="word" label={t.acct.resetWordLabel} autoComplete="off" isRequired />
			{hasPassword ? (
				<TextField
					name="password"
					type="password"
					label={t.acct.currentPassword}
					autoComplete="current-password"
					isRequired
				/>
			) : null}
			<SubmitButton variant="danger">{t.acct.resetButton}</SubmitButton>
		</FormRoot>
	);
}

function Body({ hasPassword, onDone }: { hasPassword: boolean; onDone: () => void }) {
	// Asked again on every opening: someone may have joined or left a book since.
	const preview = useAuthResetPreview({ query: { staleTime: 0, gcTime: 0 } });
	if (preview.isError) return <ErrorState onRetry={() => void preview.refetch()} />;
	if (!preview.data) return <PageSkeleton header={false} rows={2} />;
	return <Confirm preview={preview.data} hasPassword={hasPassword} onDone={onDone} />;
}

/** Start again from nothing: what goes, what stays for others, and the word (and password) that agrees to it. */
export function ResetData({ user }: { user: UserResponse }) {
	const [isOpen, setIsOpen] = useState(false);
	return (
		<div className="flex flex-col items-start gap-3">
			<p className="text-sm text-muted">{t.acct.resetLead}</p>
			<Button variant="danger-soft" onPress={() => setIsOpen(true)}>
				{t.acct.resetButton}
			</Button>
			<Modal isOpen={isOpen} onOpenChange={setIsOpen} title={t.acct.resetTitle} size="sm">
				<Body hasPassword={user.web_login_ready === true} onDone={() => setIsOpen(false)} />
			</Modal>
		</div>
	);
}
